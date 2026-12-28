"""Unit tests for the atomic finalize/commit path of the idempotency gate."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import ADMIN
from fastapi import Response
from ibex_idempotency import LedgerConflictError, LedgerError
from sqlalchemy.exc import SQLAlchemyError

from app.auth.client import ValidateResult
from app.deps import org_session
from app.errors import ApiError
from app.idempotency import IdempotencyGate, MutationOutcome
from tests.unit.idempotency_test_support import (
    _agent_response,
    _claim,
    _EventSession,
    _gate_request,
    _keyed_gate,
    _ledger,
    _owned,
    _patch_agent,
    _patch_client,
    _recording_ledger,
    _run_keyed,
    _run_patch,
)


@pytest.mark.parametrize(
    "error",
    [LedgerError("lost the claim"), LedgerConflictError("lost the claim")],
    ids=["ledger-error", "conflict"],
)
def test_finalize_failure_rolls_back_and_fails_closed_with_503(
    error: Exception,
) -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    ledger.finalize_in_transaction = AsyncMock(side_effect=error)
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
@pytest.mark.parametrize(
    ("commit_error", "expected_error", "expected_code"),
    [
        (SQLAlchemyError("commit failed"), ApiError, "SERVICE_DEGRADED"),
        (RuntimeError("commit failed"), RuntimeError, None),
    ],
    ids=["db-failure-503", "unexpected-reraise"],
)
async def test_keyed_commit_failure_rolls_back_releases_and_handles_error(
    commit_error: Exception,
    expected_error: type[Exception],
    expected_code: str | None,
) -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events, commit_error=commit_error)
    ledger, claim = _recording_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        events.append("mutate")
        return MutationOutcome(result=agent, after_commit=(callback,))

    gate = _keyed_gate(org_id=org_id, agent_id=agent_id, session=session, ledger=ledger)
    with pytest.raises(expected_error) as caught:
        await _run_keyed(gate, _mutate, agent)

    if expected_code is not None:
        assert caught.value.code == expected_code
    else:
        assert str(caught.value) == "commit failed"
    assert events == ["mutate", "finalize", "commit", "rollback", "release"]
    assert events.count("commit") == 1
    ledger.release.assert_awaited_once_with(claim)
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
