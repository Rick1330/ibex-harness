"""Unit tests for ledger-backed idempotency on agent management mutations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from authclient.permissions import ADMIN
from fastapi import Response
from ibex_idempotency import (
    KIND_CONFLICT,
    KIND_IN_PROGRESS,
    KIND_OWNED,
    KIND_REPLAY,
    ClaimOutcome,
    ClaimToken,
    LedgerConflictError,
    LedgerError,
)
from sqlalchemy.exc import SQLAlchemyError

from app.auth.client import ValidateResult
from app.deps import org_session
from app.errors import ApiError
from app.idempotency import IdempotencyGate, MutationOutcome
from app.schemas.agents import AgentResponse
from app.services.agents import PendingRevocations
from tests.unit.org_user_test_support import (
    ManagedClientOpts,
    bearer_headers,
    patched_managed_client,
)

_KEY_HEADER = "Idempotency-Key"


def _agent_response(*, org_id: UUID, agent_id: UUID | None = None) -> AgentResponse:
    now = datetime.now(UTC)
    return AgentResponse(
        id=agent_id or uuid4(),
        org_id=org_id,
        slug="support",
        name="Support",
        status="active",
        created_at=now,
        updated_at=now,
    )


def _claim(org_id: UUID, agent_id: UUID, *, key: str = "unit-key") -> ClaimToken:
    return ClaimToken(
        claim_id=uuid4(),
        org_id=org_id,
        agent_id=agent_id,
        key=key,
        request_hash="a" * 64,
        version=1,
    )


def _ledger(*results: ClaimOutcome | Exception) -> SimpleNamespace:
    """Duck-typed ledger double: claim yields ``results``; mutations record."""
    return SimpleNamespace(
        claim=AsyncMock(side_effect=list(results)),
        finalize_in_transaction=AsyncMock(),
        release=AsyncMock(),
    )


def _owned(claim: ClaimToken) -> ClaimOutcome:
    return ClaimOutcome(kind=KIND_OWNED, claim=claim)


def _replay(claim: ClaimToken, *, status: int, response: bytes) -> ClaimOutcome:
    return ClaimOutcome(
        kind=KIND_REPLAY, claim=claim, status=status, response=response
    )


def _conflict(claim: ClaimToken) -> ClaimOutcome:
    return ClaimOutcome(kind=KIND_CONFLICT, claim=claim)


def _in_progress(claim: ClaimToken, *, retry_after: int) -> ClaimOutcome:
    return ClaimOutcome(
        kind=KIND_IN_PROGRESS, claim=claim, retry_after=retry_after
    )


def _patch_client(
    *,
    org_id: UUID,
    ledger: SimpleNamespace | None,
    mutation: AsyncMock,
    result: ValidateResult | None = None,
):
    """Patch the addressed-agent lookup and the mutation for one PATCH request."""
    opts = ManagedClientOpts(
        org_id=org_id,
        result=result,
        idempotency_ledger=ledger,
    )
    return patched_managed_client(
        opts, "app.routers.agents.agent_service.patch_agent_in_session", mutation
    )


def _patch_agent(
    client,
    agent: AgentResponse,
    *,
    key: str | None = None,
    body: dict | None = None,
):
    headers = bearer_headers()
    if key is not None:
        headers[_KEY_HEADER] = key
    return client.patch(
        f"/v1/agents/{agent.id}",
        headers=headers,
        json=body if body is not None else {"name": "Renamed"},
    )


def _run_patch(
    *,
    ledger: SimpleNamespace | None,
    mutation: AsyncMock,
    key: str | None = "unit-key",
    body: dict | None = None,
):
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    with _patch_client(
        org_id=org_id, ledger=ledger, mutation=mutation
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        response = _patch_agent(client, agent, key=key, body=body)
    return org_id, agent, response


def test_absent_or_blank_key_never_touches_the_ledger() -> None:
    mutation = AsyncMock(return_value=_agent_response(org_id=uuid4()))
    ledger = _ledger()
    for key in (None, "", "   "):
        _run_patch(ledger=ledger, mutation=mutation, key=key)
    ledger.claim.assert_not_awaited()
    assert mutation.await_count == 3


def test_replay_returns_the_stored_response_without_running_the_mutation() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(
        _replay(
            claim,
            status=200,
            response=json.dumps({"id": str(agent.id)}).encode(),
        )
    )
    mutation = AsyncMock()
    with _patch_client(
        org_id=org_id, ledger=ledger, mutation=mutation
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 200
    assert response.json() == {"id": str(agent.id)}
    assert response.headers["x-idempotency-replayed"] == "true"
    mutation.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()


def test_replay_of_a_delete_is_an_empty_204() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_replay(claim, status=204, response=b""))
    with _patch_client(
        org_id=org_id, ledger=ledger, mutation=AsyncMock()
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        response = client.delete(
            f"/v1/agents/{agent.id}",
            headers={**bearer_headers(), _KEY_HEADER: "unit-key"},
        )

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["x-idempotency-replayed"] == "true"


def test_conflicting_request_hash_is_409_key_reuse() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger(_conflict(_claim(org_id, agent.id)))
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
    mutation.assert_not_awaited()


def test_in_progress_claim_is_409_with_retry_after() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger(
        _in_progress(_claim(org_id, agent.id), retry_after=7)
    )
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_IN_PROGRESS"
    assert response.headers["retry-after"] == "7"
    mutation.assert_not_awaited()


def test_ledger_error_fails_closed_with_503() -> None:
    ledger = _ledger(LedgerError("ledger down"))
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "SERVICE_DEGRADED"
    assert error["message"] == "Idempotency ledger unavailable"
    mutation.assert_not_awaited()


def test_oversized_key_is_400_before_any_claim() -> None:
    ledger = _ledger()
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation, key="k" * 257)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (
        response.json()["error"]["field_errors"][0]["field"]
        == "header.Idempotency-Key"
    )
    ledger.claim.assert_not_awaited()
    mutation.assert_not_awaited()


def test_payload_outside_the_jcs_domain_is_400_before_any_claim() -> None:
    """A big integer cannot be canonicalized: reject, never round and claim."""
    ledger = _ledger()
    mutation = AsyncMock()
    _, _, response = _run_patch(
        ledger=ledger,
        mutation=mutation,
        body={"config": {"too_large": 1 << 53}},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["message"] == "Request body cannot be canonicalized"
    ledger.claim.assert_not_awaited()
    mutation.assert_not_awaited()


def test_foreign_agent_is_404_with_zero_claims() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger()
    mutation = AsyncMock()
    foreign_lookup = AsyncMock(side_effect=ApiError(code="NOT_FOUND", message="Agent not found"))
    with (
        _patch_client(org_id=org_id, ledger=ledger, mutation=mutation) as (
            client,
            _res,
            _pub,
        ),
        patch("app.routers.agents.agent_service.get_agent", new=foreign_lookup),
        patch(
            "app.routers.agents.agent_service.agent_target_exists",
            new=AsyncMock(return_value=False),
        ),
    ):
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    ledger.claim.assert_not_awaited()
    mutation.assert_not_awaited()


def test_soft_deleted_target_still_replays_a_completed_delete() -> None:
    """The replay of a DELETE must resolve the agent the delete soft-deleted."""
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_replay(claim, status=204, response=b""))
    with (
        _patch_client(
        org_id=org_id, ledger=ledger, mutation=AsyncMock()
    ) as (client, _res, _pub), patch(
            "app.routers.agents.agent_service.get_agent",
            new=AsyncMock(
                side_effect=ApiError(code="NOT_FOUND", message="Agent not found")
            ),
        ),
        patch(
            "app.routers.agents.agent_service.agent_target_exists",
            new=AsyncMock(return_value=True),
        ),
    ):
        response = client.delete(
            f"/v1/agents/{agent.id}",
            headers={**bearer_headers(), _KEY_HEADER: "unit-key"},
        )

    assert response.status_code == 204
    assert response.headers["x-idempotency-replayed"] == "true"
    ledger.claim.assert_awaited_once()


def test_soft_deleted_target_with_a_fresh_key_is_404_and_releases() -> None:
    """The existence fallback may serve a replay, never a new claim."""
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    soft_delete = AsyncMock()
    with (
        _patch_client(org_id=org_id, ledger=ledger, mutation=AsyncMock()) as (
            client,
            _res,
            _pub,
        ),
        patch(
            "app.routers.agents.agent_service.get_agent",
            new=AsyncMock(
                side_effect=ApiError(code="NOT_FOUND", message="Agent not found")
            ),
        ),
        patch(
            "app.routers.agents.agent_service.agent_target_exists",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.routers.agents.agent_service.soft_delete_agent_in_session", new=soft_delete
        ),
    ):
        response = client.delete(
            f"/v1/agents/{agent.id}",
            headers={**bearer_headers(), _KEY_HEADER: "unit-key"},
        )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    ledger.release.assert_awaited_once_with(claim)
    ledger.finalize_in_transaction.assert_not_awaited()
    soft_delete.assert_not_awaited()


def test_unauthorized_caller_is_403_before_any_claim() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger()
    mutation = AsyncMock()
    with _patch_client(
        org_id=org_id,

        ledger=ledger,
        mutation=mutation,
        result=ValidateResult(org_id=org_id, permissions=0, user_id=str(uuid4())),
    ) as (client, _res, _pub):
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 403
    ledger.claim.assert_not_awaited()
    mutation.assert_not_awaited()


def test_unwired_ledger_fails_closed_with_503() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    mutation = AsyncMock()
    with _patch_client(
        org_id=org_id, ledger=None, mutation=mutation
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    mutation.assert_not_awaited()


def test_failed_mutation_releases_the_claim_and_is_not_finalized() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    mutation = AsyncMock(
        side_effect=ApiError(code="AGENT_HAS_SESSIONS", message="busy")
    )
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    ledger.release.assert_awaited_once_with(claim)
    ledger.finalize_in_transaction.assert_not_awaited()


def test_ledger_calls_are_measured() -> None:
    from prometheus_client import REGISTRY

    name = "ibex_api_idempotency_ledger_requests_total"
    labels = {"operation": "claim", "outcome": "ok"}
    before = REGISTRY.get_sample_value(name, labels) or 0.0

    ledger = _ledger(_owned(_claim(uuid4(), uuid4())))
    _run_patch(
        ledger=ledger,
        mutation=AsyncMock(return_value=_agent_response(org_id=uuid4())),
    )

    assert REGISTRY.get_sample_value(name, labels) == before + 1


def test_successful_mutation_finalizes_the_claim() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    mutation = AsyncMock(return_value=agent)
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 200
    ledger.finalize_in_transaction.assert_awaited_once()
    call = ledger.finalize_in_transaction.await_args
    assert call.args[1] == claim
    assert call.kwargs["status"] == 200
    assert json.loads(call.kwargs["response"])["id"] == str(agent.id)
    ledger.release.assert_not_awaited()


def test_finalize_failure_rolls_back_and_fails_closed_with_503() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    ledger.finalize_in_transaction = AsyncMock(side_effect=LedgerError("lost the claim"))
    mutation = AsyncMock(return_value=agent)
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    mutation.assert_awaited_once()
    ledger.release.assert_awaited_once_with(claim)


def test_keyed_commit_db_failure_returns_503_envelope() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    session = SimpleNamespace(
        commit=AsyncMock(side_effect=SQLAlchemyError("commit failed")),
        rollback=AsyncMock(),
    )

    async def _session_override():
        yield session

    mutation = AsyncMock(return_value=agent)
    with _patch_client(
        org_id=org_id, ledger=ledger, mutation=mutation
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        client.app.dependency_overrides[org_session] = _session_override
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "SERVICE_DEGRADED"
    assert error["message"] == "Idempotency ledger unavailable"
    session.commit.assert_awaited_once()
    session.rollback.assert_awaited_once()
    ledger.release.assert_awaited_once_with(claim)


def test_finalize_conflict_rolls_back_and_fails_closed_with_503() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    ledger.finalize_in_transaction = AsyncMock(
        side_effect=LedgerConflictError("lost the claim")
    )
    mutation = AsyncMock(return_value=agent)
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    ledger.release.assert_awaited_once_with(claim)


def test_lifecycle_replay_never_reruns_the_transition() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(
        _replay(claim, status=200, response=b'{"status":"active"}')
    )
    lifecycle = AsyncMock(return_value=agent)
    with (
        _patch_client(
        org_id=org_id, ledger=ledger, mutation=lifecycle
    ) as (client, _res, _pub), patch(
            "app.routers.agents.agent_service.get_agent",
            new=AsyncMock(return_value=agent),
        ),
        patch(
            "app.routers.agents.agent_service.set_agent_status_in_session", new=lifecycle
        ),
    ):
        response = client.post(
            f"/v1/agents/{agent.id}/activate",
            headers={**bearer_headers(), _KEY_HEADER: "unit-key"},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "active"}
    assert response.headers["x-idempotency-replayed"] == "true"
    lifecycle.assert_not_awaited()


def test_admin_permission_is_the_only_permission_needed_by_the_gate() -> None:
    """The gate reuses RequireOrgSettings: ADMIN alone (no metadata bit) passes."""
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    mutation = AsyncMock(return_value=agent)
    with _patch_client(
        org_id=org_id,

        ledger=ledger,
        mutation=mutation,
        result=ValidateResult(
            org_id=org_id, permissions=ADMIN, user_id=str(uuid4())
        ),
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        response = _patch_agent(client, agent)

    assert response.status_code == 200


def test_unknown_claim_kind_fails_closed() -> None:
    ledger = _ledger(ClaimOutcome(kind="unexpected"))
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 503
    mutation.assert_not_awaited()


def test_target_lookup_failure_that_is_not_404_propagates() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger()
    with _patch_client(org_id=org_id, ledger=ledger, mutation=AsyncMock()) as (
        client,
        _res,
        _pub,
    ), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(
            side_effect=ApiError(code="INSUFFICIENT_PERMISSIONS", message="no")
        ),
    ):
        response = _patch_agent(client, agent, key="unit-key")

    assert response.status_code == 403
    ledger.claim.assert_not_awaited()


def test_route_template_missing_is_an_internal_error() -> None:
    from starlette.requests import Request

    from app.idempotency import _route_template

    request = Request({"type": "http", "method": "POST", "path": "/x", "headers": []})
    with pytest.raises(ApiError) as caught:
        _route_template(request)

    assert caught.value.code == "INTERNAL_ERROR"


def test_in_progress_without_retry_after_has_no_header() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger(
        ClaimOutcome(kind=KIND_IN_PROGRESS, claim=_claim(org_id, agent.id))
    )
    _, _, response = _run_patch(ledger=ledger, mutation=AsyncMock())

    assert response.status_code == 409
    assert "retry-after" not in response.headers


def test_render_failure_releases_the_claim() -> None:
    ledger = _ledger(_owned(_claim(uuid4(), uuid4())))
    mutation = AsyncMock(return_value=_agent_response(org_id=uuid4()))
    with (
        patch("app.idempotency._render_result", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        _run_patch(ledger=ledger, mutation=mutation)

    ledger.release.assert_awaited_once()
    ledger.finalize_in_transaction.assert_not_awaited()


def test_non_2xx_owned_result_releases_and_returns_it() -> None:
    ledger = _ledger(_owned(_claim(uuid4(), uuid4())))
    mutation = AsyncMock(return_value=Response(status_code=409))
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    ledger.release.assert_awaited_once()
    ledger.finalize_in_transaction.assert_not_awaited()


def test_release_failure_keeps_the_original_error() -> None:
    ledger = _ledger(_owned(_claim(uuid4(), uuid4())))
    ledger.release = AsyncMock(side_effect=LedgerError("release down"))
    mutation = AsyncMock(
        side_effect=ApiError(code="AGENT_HAS_SESSIONS", message="busy")
    )
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AGENT_HAS_SESSIONS"


def test_owned_delete_finalizes_the_empty_204() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    pending = PendingRevocations(org_id, ())
    with _patch_client(
        org_id=org_id, ledger=ledger, mutation=AsyncMock()
    ) as (client, _res, _pub), patch(
        "app.routers.agents.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ), patch(
        "app.routers.agents.agent_service.soft_delete_agent_in_session",
        new=AsyncMock(return_value=pending),
    ):
        response = client.delete(
            f"/v1/agents/{agent.id}",
            headers={**bearer_headers(), _KEY_HEADER: "unit-key"},
        )

    assert response.status_code == 204
    call = ledger.finalize_in_transaction.await_args
    assert call.args[1] == claim
    assert call.kwargs == {"status": 204, "response": b""}


class _EventSession:
    def __init__(self, events: list[str], *, commit_error: Exception | None = None) -> None:
        self.events = events
        self._commit_error = commit_error

    async def commit(self) -> None:
        self.events.append("commit")
        if self._commit_error is not None:
            raise self._commit_error

    async def rollback(self) -> None:
        self.events.append("rollback")


def _gate_request() -> object:
    from starlette.requests import Request

    route = SimpleNamespace(path="/v1/agents/{agent_id}", status_code=200)
    return Request(
        {
            "type": "http",
            "method": "PATCH",
            "path": "/v1/agents/x",
            "headers": [],
            "route": route,
        }
    )


def _keyed_gate(
    *,
    org_id: UUID,
    agent_id: UUID,
    session: _EventSession,
    ledger: SimpleNamespace,
) -> IdempotencyGate:
    return IdempotencyGate(
        request=_gate_request(),  # type: ignore[arg-type]
        token=ValidateResult(org_id=org_id, permissions=ADMIN, user_id=str(uuid4())),
        session=session,  # type: ignore[arg-type]
        agent_id=agent_id,
        key="unit-key",
        ledger=ledger,  # type: ignore[arg-type]
    )


async def _run_keyed(
    gate: IdempotencyGate, mutate, agent: AgentResponse
):
    with patch(
        "app.idempotency.agent_service.get_agent",
        new=AsyncMock(return_value=agent),
    ):
        return await gate.execute(payload={"name": "X"}, mutate=mutate)


def _recording_ledger(org_id: UUID, agent_id: UUID, events: list[str]):
    claim = _claim(org_id, agent_id)

    async def _finalize(session, c, *, status, response):
        assert c == claim
        events.append("finalize")

    async def _release(c):
        assert c == claim
        events.append("release")

    ledger = _ledger(_owned(claim))
    ledger.finalize_in_transaction = AsyncMock(side_effect=_finalize)
    ledger.release = AsyncMock(side_effect=_release)
    return ledger, claim


@pytest.mark.asyncio
async def test_keyed_gate_finalizes_before_commit_and_runs_callback_after() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _callback() -> None:
        events.append("callback")

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(_callback,))

    result = await _run_keyed(
        _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger),
        _mutate,
        agent,
    )

    assert result is agent
    assert events == ["mutate", "finalize", "commit", "callback"]
    ledger.release.assert_not_awaited()
    assert ledger.finalize_in_transaction.await_args.args[0] is session


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [LedgerError("lost the claim"), LedgerConflictError("stale owner")],
    ids=["ledger-error", "conflict"],
)
async def test_keyed_finalize_failure_rolls_back_releases_and_returns_503(
    error: Exception,
) -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    ledger.finalize_in_transaction = AsyncMock(side_effect=error)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(callback,))

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    with pytest.raises(ApiError) as caught:
        await _run_keyed(gate, _mutate, agent)

    assert caught.value.code == "SERVICE_DEGRADED"
    assert events == ["mutate", "rollback", "release"]
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_keyed_mutation_exception_rolls_back_and_releases() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _mutate():
        events.append("mutate")
        raise ApiError(code="AGENT_HAS_SESSIONS", message="busy")

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    with pytest.raises(ApiError):
        await _run_keyed(gate, _mutate, agent)

    assert events == ["mutate", "rollback", "release"]
    ledger.finalize_in_transaction.assert_not_awaited()


@pytest.mark.asyncio
async def test_keyed_non_2xx_result_rolls_back_and_releases() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(
            result=Response(status_code=409), after_commit=(callback,)
        )

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result.status_code == 409
    assert events == ["mutate", "rollback", "release"]
    ledger.finalize_in_transaction.assert_not_awaited()
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_keyed_commit_db_failure_rolls_back_releases_and_returns_503() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events, commit_error=SQLAlchemyError("commit failed"))
    ledger, claim = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(callback,))

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    with pytest.raises(ApiError) as caught:
        await _run_keyed(gate, _mutate, agent)

    assert caught.value.code == "SERVICE_DEGRADED"
    assert events == ["mutate", "finalize", "commit", "rollback", "release"]
    assert events.count("commit") == 1
    ledger.release.assert_awaited_once_with(claim)
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_keyed_commit_unexpected_exception_rolls_back_releases_and_reraises() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events, commit_error=RuntimeError("commit failed"))
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(callback,))

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    with pytest.raises(RuntimeError, match="commit failed"):
        await _run_keyed(gate, _mutate, agent)

    assert events == ["mutate", "finalize", "commit", "rollback", "release"]
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_callback_failure_after_commit_is_logged_and_ignored(caplog) -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _bad_callback() -> None:
        events.append("callback")
        raise RuntimeError("publish down")

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(_bad_callback,))

    caplog.set_level("WARNING", logger="app.idempotency")
    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    assert events == ["mutate", "finalize", "commit", "callback"]
    assert "post-commit callback failed" in caplog.text


@pytest.mark.asyncio
async def test_unkeyed_gate_commits_runs_callback_and_never_touches_ledger() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger = _ledger()
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _callback() -> None:
        events.append("callback")

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(_callback,))

    gate = IdempotencyGate(
        request=_gate_request(),  # type: ignore[arg-type]
        token=ValidateResult(org_id=org_id, permissions=ADMIN, user_id=str(uuid4())),
        session=session,  # type: ignore[arg-type]
        agent_id=agent_id,
        key=None,
        ledger=ledger,
    )
    result = await gate.execute(payload={}, mutate=_mutate)

    assert result is agent
    assert events == ["mutate", "commit", "callback"]
    ledger.claim.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()
    ledger.release.assert_not_awaited()


class _StubResult:
    def __init__(self, row: object) -> None:
        self._row = row

    def first(self) -> object:
        return self._row


class _StubSession:
    def __init__(self, row: object) -> None:
        self._row = row
        self.calls: list[tuple[str, dict]] = []

    async def execute(self, statement: object, params: dict) -> _StubResult:
        self.calls.append((str(statement), params))
        return _StubResult(self._row)


async def test_agent_target_exists_binds_org_and_reports_row() -> None:
    from app.services.agents import agent_target_exists

    org_id, agent_id = uuid4(), uuid4()
    present = _StubSession(("x",))
    assert await agent_target_exists(present, org_id, agent_id) is True
    assert present.calls[0][1] == {"agent_id": str(agent_id), "org_id": str(org_id)}
    assert "org_id = CAST(:org_id AS uuid)" in present.calls[0][0]
    assert await agent_target_exists(_StubSession(None), org_id, agent_id) is False
