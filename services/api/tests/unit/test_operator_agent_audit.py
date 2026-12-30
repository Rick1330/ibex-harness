"""Unit tests for the operator agent lifecycle audit append helper."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from apierror_py import SERVICE_DEGRADED
from sqlalchemy.exc import SQLAlchemyError

from app.errors import ApiError
from app.operator_agent_audit import (
    OperatorAgentAuditContext,
    OperatorAgentAuditOutcome,
    append_operator_agent_audit,
)


def _session(*, error: BaseException | None = None) -> AsyncMock:
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=error) if error is not None else AsyncMock()
    return session


def _context(values: dict[str, object]) -> OperatorAgentAuditContext:
    return OperatorAgentAuditContext(
        org_id=values["org_id"],  # type: ignore[arg-type]
        agent_id=values["agent_id"],  # type: ignore[arg-type]
        actor_user_id=values["actor_user_id"],  # type: ignore[arg-type]
        action=str(values["action"]),
        step_up_jti=str(values["step_up_jti"]),
        request_id=str(values["request_id"]),
    )


async def _call(session: AsyncMock, **overrides: object) -> None:
    values: dict[str, object] = {
        "org_id": uuid4(),
        "actor_user_id": str(uuid4()),
        "action": "operator.agent.pause",
        "agent_id": str(uuid4()),
        "status_after": "paused",
        "step_up_jti": "jti-abc",
        "idempotency_keyed": True,
        "request_id": str(uuid4()),
    }
    values.update(overrides)
    await append_operator_agent_audit(
        session,
        _context(values),
        OperatorAgentAuditOutcome(
            status_after=str(values["status_after"]),
            idempotency_keyed=bool(values["idempotency_keyed"]),
        ),
    )


async def test_append_passes_only_identifier_and_metadata_parameters() -> None:
    session = _session()
    org_id, actor, agent, request_id = uuid4(), uuid4(), uuid4(), str(uuid4())

    await _call(
        session,
        org_id=org_id,
        actor_user_id=str(actor),
        agent_id=str(agent),
        request_id=request_id,
    )

    session.execute.assert_awaited_once()
    statement, params = session.execute.await_args.args
    assert "ibex_core.operator_agent_audit_append" in str(statement)
    assert params == {
        "org_id": str(org_id),
        "actor_user_id": str(actor),
        "action": "operator.agent.pause",
        "agent_id": str(agent),
        "status_after": "paused",
        "step_up_jti": "jti-abc",
        "idempotency_keyed": True,
        "request_id": request_id,
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"actor_user_id": "not-a-uuid"},
        {"actor_user_id": ""},
        {"agent_id": "not-a-uuid"},
        {"org_id": "not-a-uuid"},
    ],
    ids=["bad-actor", "empty-actor", "bad-agent", "bad-org"],
)
async def test_invalid_identifiers_fail_closed_without_executing(
    caplog: pytest.LogCaptureFixture,
    overrides: dict[str, object],
) -> None:
    session = _session()
    with (
        caplog.at_level(logging.WARNING, logger="app.operator_agent_audit"),
        pytest.raises(ApiError) as exc,
    ):
        await _call(session, **overrides)

    assert exc.value.code == SERVICE_DEGRADED
    assert exc.value.message == "audit unavailable"
    session.execute.assert_not_awaited()
    assert "not-a-uuid" not in caplog.text
    assert "error_class=ValueError" in caplog.text


@pytest.mark.parametrize(
    "error",
    [SQLAlchemyError("secret-db-message"), OSError("secret-os-message")],
    ids=["sqlalchemy", "os"],
)
async def test_append_failure_is_503_with_sanitized_log(
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    session = _session(error=error)
    actor, agent = str(uuid4()), str(uuid4())
    with (
        caplog.at_level(logging.WARNING, logger="app.operator_agent_audit"),
        pytest.raises(ApiError) as exc,
    ):
        await _call(
            session,
            actor_user_id=actor,
            agent_id=agent,
            step_up_jti="secret-jti-value",
        )

    assert exc.value.code == SERVICE_DEGRADED
    assert exc.value.message == "audit unavailable"
    assert type(error).__name__ in caplog.text
    for forbidden in (actor, agent, "secret-jti-value", str(error)):
        assert forbidden not in caplog.text
    assert "org_id=" in caplog.text


async def test_append_accepts_uuid_instances() -> None:
    session = _session()
    actor, agent = uuid4(), uuid4()
    await _call(session, actor_user_id=actor, agent_id=agent)
    params = session.execute.await_args.args[1]
    assert isinstance(actor, UUID)
    assert params["actor_user_id"] == str(actor)
    assert params["agent_id"] == str(agent)
