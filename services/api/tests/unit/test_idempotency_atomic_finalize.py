"""Unit tests for the atomic finalize/commit path of the idempotency gate."""

from __future__ import annotations

from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import Response
from ibex_idempotency import LedgerConflictError, LedgerError
from sqlalchemy.exc import SQLAlchemyError

from app.deps import org_session
from app.errors import ApiError
from app.idempotency import IdempotencyGate, MutationOutcome
from app.schemas.agents import AgentResponse
from tests.unit.idempotency_test_support import (
    _agent_response,
    _claim,
    _EventSession,
    _gate,
    _ledger,
    _owned,
    _patch_agent,
    _patch_client,
    _recording_ledger,
    _run_keyed,
    _run_patch,
)


class _UnkeyedCase(NamedTuple):
    events: list[str]
    agent: AgentResponse
    gate: IdempotencyGate
    ledger: SimpleNamespace


def _unkeyed_case(
    *,
    commit_error: Exception | None = None,
    rollback_error: Exception | None = None,
) -> _UnkeyedCase:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(
        events, commit_error=commit_error, rollback_error=rollback_error
    )
    ledger = _ledger()
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    gate = _gate((org_id, agent_id), session, ledger=ledger)
    return _UnkeyedCase(events=events, agent=agent, gate=gate, ledger=ledger)


def _assert_ledger_untouched(ledger: SimpleNamespace) -> None:
    ledger.claim.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()
    ledger.release.assert_not_awaited()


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
        _gate((org_id, agent_id), session, key="unit-key", ledger=ledger),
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

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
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

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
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

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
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

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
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
    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    assert events == ["mutate", "finalize", "commit", "callback"]
    assert "post-commit callback failed" in caplog.text


@pytest.mark.asyncio
async def test_unkeyed_gate_commits_runs_callback_and_never_touches_ledger() -> None:
    case = _unkeyed_case()

    async def _callback() -> None:
        case.events.append("callback")

    async def _mutate() -> MutationOutcome:
        case.events.append("mutate")
        return MutationOutcome(result=case.agent, after_commit=(_callback,))

    result = await case.gate.execute(payload={}, mutate=_mutate)

    assert result is case.agent
    assert case.events == ["mutate", "commit", "callback"]
    _assert_ledger_untouched(case.ledger)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        ApiError(code="AGENT_HAS_SESSIONS", message="busy"),
        RuntimeError("mutation failed"),
    ],
    ids=["api-error", "runtime-error"],
)
async def test_unkeyed_mutation_exception_rolls_back_and_reraises(
    error: Exception,
) -> None:
    case = _unkeyed_case()

    async def _mutate():
        case.events.append("mutate")
        raise error

    with pytest.raises(type(error)) as caught:
        await case.gate.execute(payload={}, mutate=_mutate)

    assert caught.value is error
    assert case.events == ["mutate", "rollback"]
    _assert_ledger_untouched(case.ledger)


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [409, 302])
async def test_unkeyed_non_2xx_response_rolls_back_and_returns_response(
    status_code: int,
) -> None:
    case = _unkeyed_case()
    response = Response(status_code=status_code)

    async def _mutate():
        case.events.append("mutate")
        return response

    result = await case.gate.execute(payload={}, mutate=_mutate)

    assert result is response
    assert case.events == ["mutate", "rollback"]
    _assert_ledger_untouched(case.ledger)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "commit_error",
    [SQLAlchemyError("commit failed"), RuntimeError("commit failed")],
    ids=["db-failure", "unexpected"],
)
async def test_unkeyed_commit_failure_rolls_back_and_reraises(
    commit_error: Exception,
) -> None:
    case = _unkeyed_case(commit_error=commit_error)
    callback = AsyncMock()

    async def _mutate() -> MutationOutcome:
        case.events.append("mutate")
        return MutationOutcome(result=case.agent, after_commit=(callback,))

    with pytest.raises(type(commit_error)) as caught:
        await case.gate.execute(payload={}, mutate=_mutate)

    assert caught.value is commit_error
    assert case.events == ["mutate", "commit", "rollback"]
    assert case.events.count("commit") == 1
    callback.assert_not_awaited()
    _assert_ledger_untouched(case.ledger)


@pytest.mark.asyncio
async def test_unkeyed_plain_return_value_commits_without_callbacks() -> None:
    case = _unkeyed_case()

    async def _mutate():
        case.events.append("mutate")
        return case.agent

    result = await case.gate.execute(payload={}, mutate=_mutate)

    assert result is case.agent
    assert case.events == ["mutate", "commit"]
    _assert_ledger_untouched(case.ledger)


@pytest.mark.asyncio
async def test_rollback_failure_logs_warning_and_preserves_original_error(
    caplog,
) -> None:
    case = _unkeyed_case(rollback_error=RuntimeError("connection lost"))
    mutation_error = RuntimeError("mutation failed")

    async def _mutate():
        case.events.append("mutate")
        raise mutation_error

    caplog.set_level("WARNING", logger="app.idempotency")
    with pytest.raises(RuntimeError) as caught:
        await case.gate.execute(payload={}, mutate=_mutate)

    assert caught.value is mutation_error
    assert case.events == ["mutate", "rollback"]
    assert "rollback failed" in caplog.text
    assert "connection lost" not in caplog.text
    case.ledger.release.assert_not_awaited()
