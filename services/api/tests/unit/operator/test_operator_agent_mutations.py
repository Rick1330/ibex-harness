"""Operator-session agent lifecycle mutation route tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Self
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from apierror_py import (
    AGENT_STATUS_CONFLICT,
    INSUFFICIENT_PERMISSIONS,
    NOT_FOUND,
    VALIDATION_ERROR,
)
from authclient.permissions import OPERATOR_METADATA_READ, ORG_SETTINGS_WRITE
from ibex_idempotency import IDEMPOTENCY_CONTRACT, fingerprint_request

from app.auth.client import StaticTokenValidator, ValidateResult
from app.deps import operator_org_session
from app.errors import ApiError
from app.idempotency import IDEMPOTENCY_HEADER, REPLAYED_HEADER
from app.schemas.agents import AgentResponse
from app.schemas.operator_agents import OperatorAgent
from app.services.agents import AgentRef, PendingRevocations
from tests.unit.idempotency_test_support import _claim, _ledger, _owned, _replay
from tests.unit.operator.conftest import (
    CSRF_SECRET,
    create_operator_app,
    login_with_csrf,
    operator_settings,
)

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
PAT = "ibex_pat_operator_agent_mutations"
ACTIONS = ("activate", "pause", "archive")


def _agent(
    org_id: UUID,
    *,
    agent_id: UUID | None = None,
    status: str = "active",
) -> AgentResponse:
    return AgentResponse(
        id=agent_id or uuid4(),
        org_id=org_id,
        slug="support-triage",
        name="Support triage",
        description="Triage inbound support",
        status=status,  # type: ignore[arg-type]
        default_provider="openai",
        default_model="gpt-4.1",
        config={"secret": "must-not-leak"},
        metadata={"internal": "must-not-leak"},
        tags=["support"],
        total_sessions=12,
        total_memories=34,
        total_tokens_used=5600,
        last_active_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )


class _RoleResult:
    def __init__(self, role: object) -> None:
        self._role = role

    def scalar_one_or_none(self) -> object:
        return self._role


class _RoleSession:
    def __init__(self, role: object) -> None:
        self.role = role
        self.queries: list[tuple[str, dict[str, object]]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute(self, statement: object, params: dict[str, object]) -> _RoleResult:
        self.queries.append((str(statement), dict(params)))
        return _RoleResult(self.role)


class _MutationSession:
    """Session double that records commit/rollback ordering."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.commit = AsyncMock(side_effect=self._commit)
        self.rollback = AsyncMock(side_effect=self._rollback)

    async def _commit(self) -> None:
        self.events.append("commit")

    async def _rollback(self) -> None:
        self.events.append("rollback")


class _RecordingPublisher:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.token_events: list[tuple[str, str]] = []

    async def publish_token_revoked(self, org_id: str, token_id: str) -> None:
        self.events.append(f"publish:{token_id}")
        self.token_events.append((org_id, token_id))


@dataclass(frozen=True)
class _HarnessOptions:
    role: object = "admin"
    permissions: int = ORG_SETTINGS_WRITE
    ledger: object | None = None
    settings: object | None = None
    org_id: UUID | None = None


@dataclass(frozen=True)
class _PostOptions:
    key: str | None = None
    csrf: str | None = None


@dataclass
class _Harness:
    org_id: UUID
    app: Any
    client: Any
    session: _MutationSession
    publisher: _RecordingPublisher
    role_session: _RoleSession
    role_seen: dict[str, object]
    csrf: str

    def post(
        self,
        action: str,
        agent_id: UUID,
        options: _PostOptions | None = None,
    ) -> Any:
        opts = options or _PostOptions()
        headers: dict[str, str] = {}
        token = self.csrf if opts.csrf is None else opts.csrf
        if token:
            headers["X-CSRF-Token"] = token
        if opts.key is not None:
            headers[IDEMPOTENCY_HEADER] = opts.key
        return self.client.post(
            f"/v1/operator/agents/{agent_id}/{action}",
            headers=headers,
        )


def _patch_role(monkeypatch: pytest.MonkeyPatch, role: object) -> tuple[_RoleSession, dict[str, object]]:
    role_session = _RoleSession(role)
    seen: dict[str, object] = {}

    def _session_with_org(_factory: object, org_id: str) -> _RoleSession:
        seen["org_id"] = org_id
        return role_session

    monkeypatch.setattr("app.authz.session_with_org", _session_with_org)
    return role_session, seen


def _patch_mutation(
    monkeypatch: pytest.MonkeyPatch,
    side_effect: object | None = None,
) -> AsyncMock:
    mutation = AsyncMock(side_effect=side_effect)
    monkeypatch.setattr(
        "app.agent_lifecycle.agent_service.set_agent_status_in_session", mutation
    )
    return mutation


def _patch_get_agent(monkeypatch: pytest.MonkeyPatch, agent: object) -> None:
    monkeypatch.setattr(
        "app.idempotency.agent_service.get_agent",
        AsyncMock(return_value=agent),
    )


@contextmanager
def _harness(
    monkeypatch: pytest.MonkeyPatch,
    options: _HarnessOptions | None = None,
) -> Iterator[_Harness]:
    opts = options or _HarnessOptions()
    org = opts.org_id or uuid4()
    events: list[str] = []
    session = _MutationSession(events)
    publisher = _RecordingPublisher(events)
    validator = StaticTokenValidator(
        {PAT: ValidateResult(org_id=org, permissions=opts.permissions, user_id="user-1")}
    )
    with create_operator_app(settings=opts.settings or operator_settings(), validator=validator) as (  # type: ignore[arg-type]
        app,
        client,
    ):
        role_session, seen = _patch_role(monkeypatch, opts.role)

        async def _session_override() -> Any:
            yield session

        app.dependency_overrides[operator_org_session] = _session_override
        if opts.ledger is not None:
            app.state.api.idempotency_ledger = opts.ledger
        app.state.api.token_revocation_publisher = publisher
        csrf = login_with_csrf(client, pat=PAT)
        yield _Harness(
            org_id=org,
            app=app,
            client=client,
            session=session,
            publisher=publisher,
            role_session=role_session,
            role_seen=seen,
            csrf=csrf,
        )


def _lifecycle_result(
    agent: AgentResponse,
    status: str,
    pending: PendingRevocations | None = None,
) -> Any:
    updated = _agent(agent.org_id, agent_id=agent.id, status=status)
    changes: list[tuple[object, ...]] = []

    async def _fake(session: object, ref: AgentRef, action: str) -> tuple[AgentResponse, PendingRevocations]:
        changes.append((session, ref, action))
        return updated, pending or PendingRevocations(agent.org_id, ())

    return _fake, updated, changes


@pytest.mark.parametrize(
    ("action", "initial", "expected"),
    [
        ("activate", "paused", "active"),
        ("pause", "active", "paused"),
        ("archive", "active", "archived"),
    ],
)
def test_lifecycle_mutations_return_operator_projection(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    initial: str,
    expected: str,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id, status=initial)
    fake, _, changes = _lifecycle_result(agent, expected)
    _patch_mutation(monkeypatch, fake)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        response = harness.post(action, agent.id)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(agent.id)
    assert body["status"] == expected
    assert "org_id" not in body
    assert "config" not in body
    assert "metadata" not in body
    assert len(changes) == 1
    session, ref, seen_action = changes[0]
    assert session is harness.session
    assert ref == AgentRef(org_id, agent.id)
    assert seen_action == action
    assert harness.role_seen["org_id"] == str(org_id)
    sql, params = harness.role_session.queries[0]
    assert "ibex_core.users" in sql
    assert params == {"user_id": "user-1", "org_id": str(org_id)}
    assert harness.session.events == ["commit"]


def test_mutation_without_session_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    mutation = _patch_mutation(monkeypatch)
    validator = StaticTokenValidator(
        {PAT: ValidateResult(org_id=uuid4(), permissions=ORG_SETTINGS_WRITE, user_id="u1")}
    )
    with create_operator_app(validator=validator) as (_, client):
        response = client.post(f"/v1/operator/agents/{uuid4()}/pause")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    mutation.assert_not_awaited()


@dataclass(frozen=True)
class _DenialCase:
    role: object
    permissions: int
    message: str
    action: str


_DENIAL_CASES = (
    pytest.param(
        _DenialCase("member", ORG_SETTINGS_WRITE, "Insufficient role", "pause"),
        id="member-role",
    ),
    pytest.param(
        _DenialCase("viewer", ORG_SETTINGS_WRITE, "Insufficient role", "pause"),
        id="viewer-role",
    ),
    pytest.param(
        _DenialCase(None, ORG_SETTINGS_WRITE, "Insufficient role", "pause"),
        id="missing-user",
    ),
    pytest.param(
        _DenialCase(
            "admin", OPERATOR_METADATA_READ, "Insufficient permissions", "archive"
        ),
        id="missing-org-settings-write",
    ),
)


@pytest.mark.parametrize("case", _DENIAL_CASES)
def test_denied_caller_is_403_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    case: _DenialCase,
) -> None:
    mutation = _patch_mutation(monkeypatch)
    with _harness(
        monkeypatch,
        _HarnessOptions(role=case.role, permissions=case.permissions),
    ) as harness:
        response = harness.post(case.action, uuid4())

    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == INSUFFICIENT_PERMISSIONS
    assert error["message"] == case.message
    mutation.assert_not_awaited()
    assert harness.session.events == []


def test_unauthorized_caller_is_denied_before_any_idempotency_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    ledger = _ledger()
    mutation = _patch_mutation(monkeypatch)
    with _harness(
        monkeypatch, _HarnessOptions(org_id=org_id, role="member", ledger=ledger)
    ) as harness:
        response = harness.post("pause", agent.id, _PostOptions(key="unit-key"))

    assert response.status_code == 403
    ledger.claim.assert_not_awaited()
    mutation.assert_not_awaited()


def test_keyed_missing_or_foreign_agent_is_404_without_a_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    ledger = _ledger()
    monkeypatch.setattr(
        "app.idempotency.agent_service.get_agent",
        AsyncMock(side_effect=ApiError(code=NOT_FOUND, message="Agent not found")),
    )
    monkeypatch.setattr(
        "app.idempotency.agent_service.agent_target_exists",
        AsyncMock(return_value=False),
    )
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("pause", agent.id, _PostOptions(key="unit-key"))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == NOT_FOUND
    ledger.claim.assert_not_awaited()


@dataclass(frozen=True)
class _ServiceErrorCase:
    action: str
    code: str
    status_code: int
    message: str


_SERVICE_ERROR_CASES = (
    pytest.param(
        _ServiceErrorCase("archive", NOT_FOUND, 404, "Agent not found"),
        id="missing-or-foreign-agent",
    ),
    pytest.param(
        _ServiceErrorCase(
            "pause", AGENT_STATUS_CONFLICT, 409, "Cannot apply transition"
        ),
        id="status-conflict",
    ),
    pytest.param(
        _ServiceErrorCase("pause", VALIDATION_ERROR, 400, "Cannot apply transition"),
        id="validation-error",
    ),
)


@pytest.mark.parametrize("case", _SERVICE_ERROR_CASES)
def test_service_error_propagates_status_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
    case: _ServiceErrorCase,
) -> None:
    async def _rejected(*_args: object) -> None:
        raise ApiError(code=case.code, message=case.message)

    _patch_mutation(monkeypatch, _rejected)
    with _harness(monkeypatch) as harness:
        response = harness.post(case.action, uuid4())

    assert response.status_code == case.status_code
    assert response.json()["error"]["code"] == case.code
    assert harness.session.events == ["rollback"]


def test_archive_publishes_token_revocations_after_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    fake, _, _ = _lifecycle_result(
        agent,
        "archived",
        PendingRevocations(org_id, ("tok-1", "tok-2")),
    )
    original = fake
    holder: dict[str, list[str]] = {}

    async def _recording_mutate(session: object, ref: AgentRef, action: str) -> tuple[AgentResponse, PendingRevocations]:
        events = holder.get("events")
        if events is not None:
            events.append("mutate")
        return await original(session, ref, action)

    _patch_mutation(monkeypatch, _recording_mutate)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        holder["events"] = harness.session.events
        response = harness.post("archive", agent.id)

    assert response.status_code == 200
    assert response.json()["status"] == "archived"
    assert harness.publisher.token_events == [
        (str(org_id), "tok-1"),
        (str(org_id), "tok-2"),
    ]
    assert harness.session.events == [
        "mutate",
        "commit",
        "publish:tok-1",
        "publish:tok-2",
    ]


def test_keyed_archive_finalizes_projection_then_commits_and_publishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id)
    events: list[str] = []
    ledger = _ledger(_owned(claim))

    async def _finalize(_session: object, _claim_token: object, spec: object) -> None:
        events.append("finalize")

    async def _claim_side_effect(_request: object) -> object:
        return _owned(claim)

    ledger.claim = AsyncMock(side_effect=_claim_side_effect)
    ledger.finalize_in_transaction = AsyncMock(side_effect=_finalize)
    fake, updated, _ = _lifecycle_result(
        agent,
        "archived",
        PendingRevocations(org_id, ("tok-1",)),
    )

    async def _recording_mutate(session: object, ref: AgentRef, action: str) -> tuple[AgentResponse, PendingRevocations]:
        events.append("mutate")
        return await fake(session, ref, action)

    _patch_mutation(monkeypatch, _recording_mutate)
    _patch_get_agent(monkeypatch, agent)

    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        harness.session.events = events
        harness.publisher.events = events
        events.clear()
        response = harness.post("archive", agent.id, _PostOptions(key="unit-key"))

    assert response.status_code == 200
    projection = OperatorAgent.from_agent(updated).model_dump(mode="json")
    assert response.json() == projection
    finalize_call = ledger.finalize_in_transaction.await_args
    assert finalize_call is not None
    spec = finalize_call.args[2]
    assert spec.status == 200
    assert json.loads(spec.response) == projection
    assert harness.publisher.token_events == [(str(org_id), "tok-1")]
    assert events == ["mutate", "finalize", "commit", "publish:tok-1"]
    ledger.release.assert_not_awaited()


def test_idempotency_replay_returns_stored_projection_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    archived = _agent(org_id, agent_id=agent.id, status="archived")
    projection = json.loads(OperatorAgent.from_agent(archived).model_dump_json())
    claim = _claim(org_id, agent.id)
    ledger = _ledger(
        _replay(claim, status=200, response=json.dumps(projection).encode())
    )
    mutation = _patch_mutation(monkeypatch)
    _patch_get_agent(monkeypatch, agent)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("archive", agent.id, _PostOptions(key="unit-key"))

    assert response.status_code == 200
    assert response.json() == projection
    assert response.headers[REPLAYED_HEADER] == "true"
    assert "org_id" not in response.json()
    assert "config" not in response.json()
    assert "metadata" not in response.json()
    mutation.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()
    ledger.release.assert_not_awaited()
    assert harness.publisher.token_events == []
    assert harness.session.events == []


def test_unkeyed_mutation_never_touches_the_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    ledger = _ledger()
    fake, _, changes = _lifecycle_result(agent, "paused")
    _patch_mutation(monkeypatch, fake)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("pause", agent.id)

    assert response.status_code == 200
    assert response.json()["status"] == "paused"
    assert len(changes) == 1
    ledger.claim.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize(
    "scenario",
    ["missing-double-submit", "mismatched-header", "missing-cookie"],
)
def test_lifecycle_routes_reject_invalid_csrf(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    scenario: str,
) -> None:
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch) as harness:
        if scenario == "missing-double-submit":
            response = harness.client.post(
                f"/v1/operator/agents/{uuid4()}/{action}"
            )
        elif scenario == "mismatched-header":
            response = harness.post(action, uuid4(), _PostOptions(csrf="wrong-token"))
        else:
            harness.client.cookies.delete("ibex_csrf")
            response = harness.post(action, uuid4())

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    mutation.assert_not_awaited()


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize(
    ("origin", "referer"),
    [
        ("https://evil.example", None),
        (None, "https://evil.example/settings"),
        (None, None),
    ],
    ids=["bad-origin", "bad-referer", "no-origin"],
)
def test_lifecycle_routes_enforce_origin_policy_in_protected_profile(
    action: str,
    origin: str | None,
    referer: str | None,
) -> None:
    from app.session_stub import mint_csrf_token

    settings = operator_settings(
        environment="staging",
        jwt_hmac_secret=None,
        jwt_public_keys_pem="configured-public-key",
        redis_url="redis://127.0.0.1:6379/0",
        cookie_secure=True,
    )
    csrf = mint_csrf_token(secret=CSRF_SECRET)
    headers = {
        "Cookie": f"ibex_session=opaque; ibex_csrf={csrf}",
        "X-CSRF-Token": csrf,
    }
    if origin is not None:
        headers["Origin"] = origin
    if referer is not None:
        headers["Referer"] = referer
    with create_operator_app(settings=settings) as (_, client):
        response = client.post(
            f"/v1/operator/agents/{uuid4()}/{action}",
            headers=headers,
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_failed"

def test_operator_idempotency_target_binds_verified_session_claims() -> None:
    from app.idempotency import require_operator_idempotency_target
    from app.operator_session_auth import OperatorSessionAuthorization

    org_id = uuid4()
    agent_id = uuid4()
    session = object()
    request = object()
    operator = OperatorSessionAuthorization(
        org_id=org_id,
        permissions=ORG_SETTINGS_WRITE,
        session_id="session-1",
        subject="user-1",
    )

    target = require_operator_idempotency_target(
        request,  # type: ignore[arg-type]
        agent_id,
        operator,
        session,  # type: ignore[arg-type]
    )

    assert target.request is request
    assert target.session is session
    assert target.agent_id == agent_id
    assert target.token.org_id == org_id
    assert target.token.permissions == ORG_SETTINGS_WRITE
    assert target.token.user_id == "user-1"
    assert target.token.token_id == "session-1"


def test_keyed_mutation_claim_binds_operator_route_org_and_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id, key="operator-key")
    ledger = _ledger(_owned(claim))
    fake, updated, _ = _lifecycle_result(agent, "paused")
    _patch_mutation(monkeypatch, fake)
    _patch_get_agent(monkeypatch, agent)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("pause", agent.id, _PostOptions(key="operator-key"))

    assert response.status_code == 200
    claim_call = ledger.claim.await_args
    assert claim_call is not None
    request = claim_call.args[0]
    assert request.principal.org_id == org_id
    assert request.principal.agent_id == agent.id
    assert request.key == "operator-key"
    assert request.request_hash == fingerprint_request(
        contract=IDEMPOTENCY_CONTRACT,
        method="POST",
        path="/v1/operator/agents/{agent_id}/pause",
        payload={},
    )
    assert request.operation == "management.agent.mutation"
    spec = ledger.finalize_in_transaction.await_args.args[2]
    assert json.loads(spec.response) == OperatorAgent.from_agent(updated).model_dump(
        mode="json"
    )


def test_keyed_invalid_transition_rolls_back_and_releases_without_revocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id, key="operator-key")
    ledger = _ledger(_owned(claim))

    async def _invalid(*_args: object) -> None:
        raise ApiError(code=VALIDATION_ERROR, message="Cannot archive agent in status 'active'")

    _patch_mutation(monkeypatch, _invalid)
    _patch_get_agent(monkeypatch, agent)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("archive", agent.id, _PostOptions(key="operator-key"))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == VALIDATION_ERROR
    assert harness.session.events == ["rollback"]
    ledger.release.assert_awaited_once_with(claim)
    ledger.finalize_in_transaction.assert_not_awaited()
    assert harness.publisher.token_events == []
