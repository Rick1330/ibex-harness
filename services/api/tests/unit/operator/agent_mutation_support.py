"""Shared harness for operator agent lifecycle mutation unit tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Self
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from authclient.permissions import ORG_SETTINGS_WRITE

from app.auth.client import StaticTokenValidator, ValidateResult
from app.deps import operator_org_session
from app.idempotency import IDEMPOTENCY_HEADER
from app.schemas.agents import AgentResponse
from app.services.agents import AgentRef, PendingRevocations
from tests.unit.operator.conftest import (
    StepUpSessionOptions,
    create_operator_app,
    login_with_csrf,
    mint_step_up_for_session,
    operator_settings,
)

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
PAT = "ibex_pat_operator_agent_mutations"
USER_ID = "3f0c4e18-6a0b-4d5e-9a71-2b8c0d1e2f3a"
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
    """Session double that records audit calls and commit/rollback ordering."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.audit_calls: list[tuple[str, dict[str, object]]] = []
        self.audit_error: BaseException | None = None
        self.execute = AsyncMock(side_effect=self._execute)
        self.commit = AsyncMock(side_effect=self._commit)
        self.rollback = AsyncMock(side_effect=self._rollback)

    async def _execute(
        self, statement: object, params: dict[str, object] | None = None
    ) -> object:
        self.audit_calls.append((str(statement), dict(params or {})))
        self.events.append("audit")
        if self.audit_error is not None:
            raise self.audit_error
        return object()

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
    audit_error: BaseException | None = None


@dataclass(frozen=True)
class _PostOptions:
    key: str | None = None
    csrf: str | None = None
    # None mints a valid proof for the request's action; "" omits the header.
    step_up: str | None = None
    request_id: str | None = None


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
    settings: object
    access_token: str

    def mint_step_up(self, action: str, **overrides: object) -> str:
        return mint_step_up_for_session(
            self.settings,  # type: ignore[arg-type]
            self.access_token,
            StepUpSessionOptions(action=action, **overrides),  # type: ignore[arg-type]
        )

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
        if opts.request_id is not None:
            headers["X-Request-ID"] = opts.request_id
        if opts.step_up != "":
            proof = (
                opts.step_up
                if opts.step_up is not None
                else self.mint_step_up(f"operator.agent.{action}")
            )
            headers["X-IBEX-Step-Up"] = proof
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
    session.audit_error = opts.audit_error
    publisher = _RecordingPublisher(events)
    validator = StaticTokenValidator(
        {PAT: ValidateResult(org_id=org, permissions=opts.permissions, user_id=USER_ID)}
    )
    settings_obj = opts.settings or operator_settings()
    with create_operator_app(settings=settings_obj, validator=validator) as (  # type: ignore[arg-type]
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
        access_token = client.cookies.get(
            settings_obj.dashboard_session_cookie_name
        ) or ""
        assert access_token
        yield _Harness(
            org_id=org,
            app=app,
            client=client,
            session=session,
            publisher=publisher,
            role_session=role_session,
            role_seen=seen,
            csrf=csrf,
            settings=settings_obj,
            access_token=access_token,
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
