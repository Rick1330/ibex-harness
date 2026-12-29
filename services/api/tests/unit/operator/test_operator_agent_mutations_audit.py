"""Audit append behavior on operator-session agent lifecycle mutations."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from apierror_py import (
    AGENT_STATUS_CONFLICT,
    NOT_FOUND,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
)
from sqlalchemy.exc import SQLAlchemyError

from app.errors import ApiError
from app.services.agents import PendingRevocations
from app.session_stub import peek_token_jti
from tests.unit.idempotency_test_support import (
    _claim,
    _ledger,
    _owned,
    _replay,
)
from tests.unit.operator.agent_mutation_support import (
    USER_ID,
    _agent,
    _harness,
    _HarnessOptions,
    _lifecycle_result,
    _patch_get_agent,
    _patch_mutation,
    _PostOptions,
)


@pytest.mark.parametrize(
    ("action", "initial", "expected"),
    [
        ("activate", "paused", "active"),
        ("pause", "active", "paused"),
        ("archive", "active", "archived"),
    ],
)
def test_applied_mutation_appends_one_audit_row_with_derived_context(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    initial: str,
    expected: str,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id, status=initial)
    fake, _, _ = _lifecycle_result(agent, expected)
    _patch_mutation(monkeypatch, fake)
    request_id = str(uuid4())
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        proof = harness.mint_step_up(f"operator.agent.{action}")
        response = harness.post(
            action,
            agent.id,
            _PostOptions(step_up=proof, request_id=request_id),
        )

    assert response.status_code == 200, response.text
    assert response.headers["X-Request-ID"] == request_id
    assert len(harness.session.audit_calls) == 1
    sql, params = harness.session.audit_calls[0]
    assert "ibex_core.operator_agent_audit_append" in sql
    assert params == {
        "org_id": str(org_id),
        "actor_user_id": USER_ID,
        "action": f"operator.agent.{action}",
        "agent_id": str(agent.id),
        "status_after": expected,
        "step_up_jti": peek_token_jti(proof),
        "idempotency_keyed": False,
        "request_id": request_id,
    }
    assert harness.session.events == ["audit", "commit"]


def test_keyed_mutation_marks_audit_row_as_idempotency_keyed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id, key="operator-key")
    ledger = _ledger(_owned(claim))
    fake, _, _ = _lifecycle_result(agent, "paused")
    _patch_mutation(monkeypatch, fake)
    _patch_get_agent(monkeypatch, agent)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("pause", agent.id, _PostOptions(key="operator-key"))

    assert response.status_code == 200, response.text
    assert len(harness.session.audit_calls) == 1
    params = harness.session.audit_calls[0][1]
    assert params["idempotency_keyed"] is True
    assert params["status_after"] == "paused"
    assert harness.session.events == ["audit", "commit"]


@pytest.mark.parametrize(
    "case",
    ["denied-role", "missing-step-up", "wrong-action-step-up"],
)
def test_rejected_request_appends_no_audit_row(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    mutation = _patch_mutation(monkeypatch)
    options = _HarnessOptions(org_id=org_id)
    post = _PostOptions()
    if case == "denied-role":
        options = _HarnessOptions(org_id=org_id, role="member")
    elif case == "missing-step-up":
        post = _PostOptions(step_up="")
    else:
        post = _PostOptions(step_up="placeholder")
    with _harness(monkeypatch, options) as harness:
        if case == "wrong-action-step-up":
            post = _PostOptions(step_up=harness.mint_step_up("operator.agent.activate"))
        response = harness.post("archive", agent.id, post)

    assert response.status_code == 403
    mutation.assert_not_awaited()
    assert harness.session.audit_calls == []
    harness.session.execute.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        ApiError(code=NOT_FOUND, message="Agent not found"),
        ApiError(code=VALIDATION_ERROR, message="Cannot apply transition"),
        ApiError(code=AGENT_STATUS_CONFLICT, message="Agent status changed"),
    ],
    ids=["not-found", "invalid-transition", "conflict"],
)
def test_rejected_mutation_appends_no_audit_row(
    monkeypatch: pytest.MonkeyPatch, error: ApiError
) -> None:
    async def _reject(*_args: object) -> None:
        raise error

    _patch_mutation(monkeypatch, _reject)
    with _harness(monkeypatch, _HarnessOptions(org_id=uuid4())) as harness:
        response = harness.post("pause", uuid4())

    assert response.status_code >= 400
    assert harness.session.audit_calls == []
    harness.session.execute.assert_not_awaited()
    assert harness.session.events == ["rollback"]


def test_keyed_foreign_agent_appends_no_audit_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id, agent_id=uuid4())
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
    ledger.claim.assert_not_awaited()
    assert harness.session.audit_calls == []
    harness.session.execute.assert_not_awaited()


def test_idempotent_replay_appends_no_audit_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_replay(claim, status=200, response=b"{}"))
    mutation = _patch_mutation(monkeypatch)
    _patch_get_agent(monkeypatch, agent)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post("pause", agent.id, _PostOptions(key="unit-key"))

    assert response.status_code == 200
    mutation.assert_not_awaited()
    assert harness.session.audit_calls == []
    harness.session.execute.assert_not_awaited()
    assert harness.session.events == []


def test_unkeyed_audit_failure_returns_503_and_rolls_back_without_revocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    fake, _, _ = _lifecycle_result(
        agent, "archived", PendingRevocations(org_id, ("tok-1",))
    )
    _patch_mutation(monkeypatch, fake)
    options = _HarnessOptions(org_id=org_id, audit_error=SQLAlchemyError("boom"))
    with _harness(monkeypatch, options) as harness:
        response = harness.post("archive", agent.id)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == SERVICE_DEGRADED
    assert response.json()["error"]["message"] == "audit unavailable"
    assert harness.session.events == ["audit", "rollback"]
    assert harness.publisher.token_events == []
    assert len(harness.session.audit_calls) == 1


def test_keyed_audit_failure_returns_503_and_releases_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    claim = _claim(org_id, agent.id, key="operator-key")
    ledger = _ledger(_owned(claim))
    fake, _, _ = _lifecycle_result(
        agent, "archived", PendingRevocations(org_id, ("tok-1",))
    )
    _patch_mutation(monkeypatch, fake)
    _patch_get_agent(monkeypatch, agent)
    options = _HarnessOptions(
        org_id=org_id, ledger=ledger, audit_error=OSError("boom")
    )
    with _harness(monkeypatch, options) as harness:
        response = harness.post("archive", agent.id, _PostOptions(key="operator-key"))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == SERVICE_DEGRADED
    assert response.json()["error"]["message"] == "audit unavailable"
    assert harness.session.events == ["audit", "rollback"]
    ledger.finalize_in_transaction.assert_not_awaited()
    ledger.release.assert_awaited_once_with(claim)
    assert harness.publisher.token_events == []
    assert len(harness.session.audit_calls) == 1
