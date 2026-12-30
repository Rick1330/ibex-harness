"""Shared fakes and helpers for idempotency unit tests."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from authclient.permissions import ADMIN
from ibex_idempotency import (
    KIND_CONFLICT,
    KIND_IN_PROGRESS,
    KIND_OWNED,
    KIND_REPLAY,
    KIND_TERMINAL_FAILED,
    ClaimOutcome,
    ClaimToken,
)

from app.auth.client import ValidateResult
from app.idempotency import IdempotencyGate
from app.schemas.agents import AgentResponse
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
        heartbeat=AsyncMock(return_value=True),
        heartbeat_interval_seconds=120.0,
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


def _terminal_failed(claim: ClaimToken | None = None) -> ClaimOutcome:
    return ClaimOutcome(kind=KIND_TERMINAL_FAILED, claim=claim)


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


class _EventSession:
    def __init__(
        self,
        events: list[str],
        *,
        commit_error: Exception | None = None,
        rollback_error: Exception | None = None,
    ) -> None:
        self.events = events
        self._commit_error = commit_error
        self._rollback_error = rollback_error

    async def commit(self) -> None:
        self.events.append("commit")
        if self._commit_error is not None:
            raise self._commit_error

    async def rollback(self) -> None:
        self.events.append("rollback")
        if self._rollback_error is not None:
            raise self._rollback_error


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


def _gate(
    ids: tuple[UUID, UUID],
    session: _EventSession,
    *,
    key: str | None = None,
    ledger: SimpleNamespace | None = None,
) -> IdempotencyGate:
    org_id, agent_id = ids
    return IdempotencyGate(
        request=_gate_request(),  # type: ignore[arg-type]
        token=ValidateResult(org_id=org_id, permissions=ADMIN, user_id=str(uuid4())),
        session=session,  # type: ignore[arg-type]
        agent_id=agent_id,
        key=key,
        ledger=ledger if ledger is not None else _ledger(),  # type: ignore[arg-type]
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

    async def _finalize(session, c, spec):
        del session, spec
        assert c == claim
        events.append("finalize")

    async def _release(c):
        assert c == claim
        events.append("release")

    ledger = _ledger(_owned(claim))
    ledger.finalize_in_transaction = AsyncMock(side_effect=_finalize)
    ledger.release = AsyncMock(side_effect=_release)
    return ledger, claim
