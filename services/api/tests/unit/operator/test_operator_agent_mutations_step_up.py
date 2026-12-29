"""Step-up proof enforcement on operator agent lifecycle mutations."""

from __future__ import annotations

from uuid import uuid4

import pytest
from apierror_py import INSUFFICIENT_PERMISSIONS

from tests.unit.idempotency_test_support import _ledger
from tests.unit.operator.agent_mutation_support import (
    ACTIONS,
    _agent,
    _harness,
    _HarnessOptions,
    _lifecycle_result,
    _patch_mutation,
    _PostOptions,
)


@pytest.mark.parametrize("action", ACTIONS)
def test_missing_step_up_proof_is_403_before_claim_or_mutation(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    ledger = _ledger()
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        response = harness.post(
            action,
            agent.id,
            _PostOptions(key="unit-key", step_up=""),
        )

    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == INSUFFICIENT_PERMISSIONS
    assert error["message"] == "Step-up authentication required"
    mutation.assert_not_awaited()
    ledger.claim.assert_not_awaited()
    ledger.finalize_in_transaction.assert_not_awaited()
    assert harness.session.events == []


def test_step_up_proof_for_another_action_is_403_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    ledger = _ledger()
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id, ledger=ledger)) as harness:
        wrong_action = harness.mint_step_up("operator.agent.activate")
        response = harness.post(
            "archive",
            agent.id,
            _PostOptions(key="unit-key", step_up=wrong_action),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS
    assert response.json()["error"]["message"] == "Step-up authentication required"
    mutation.assert_not_awaited()
    ledger.claim.assert_not_awaited()
    assert harness.session.events == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"session_id": "other-session"},
        {"subject": "other-user"},
        {"org_id": uuid4()},
    ],
    ids=["wrong-session", "wrong-subject", "wrong-org"],
)
def test_step_up_proof_bound_to_another_identity_is_403_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        wrong_identity = harness.mint_step_up("operator.agent.pause", **overrides)
        response = harness.post(
            "pause",
            agent.id,
            _PostOptions(key="unit-key", step_up=wrong_identity),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS
    assert response.json()["error"]["message"] == "Step-up authentication required"
    mutation.assert_not_awaited()
    assert harness.session.events == []


@pytest.mark.parametrize(
    ("ttl_seconds", "raw"),
    [(-1, None), (300, "not-a-jwt")],
    ids=["expired", "malformed"],
)
def test_expired_or_malformed_step_up_proof_is_403_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    ttl_seconds: int,
    raw: str | None,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        proof = raw if raw is not None else harness.mint_step_up(
            "operator.agent.pause", ttl_seconds=ttl_seconds
        )
        response = harness.post(
            "pause",
            agent.id,
            _PostOptions(step_up=proof),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS
    assert response.json()["error"]["message"] == "Step-up authentication required"
    mutation.assert_not_awaited()
    assert harness.session.events == []


def test_step_up_proof_without_required_permission_is_403_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    agent = _agent(org_id)
    mutation = _patch_mutation(monkeypatch)
    with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
        no_permission = harness.mint_step_up("operator.agent.pause", permissions=0)
        response = harness.post(
            "pause",
            agent.id,
            _PostOptions(step_up=no_permission),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == INSUFFICIENT_PERMISSIONS
    mutation.assert_not_awaited()
    assert harness.session.events == []


def test_valid_per_action_step_up_proof_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for action, initial, expected in (
        ("activate", "paused", "active"),
        ("pause", "active", "paused"),
        ("archive", "active", "archived"),
    ):
        org_id = uuid4()
        agent = _agent(org_id, status=initial)
        fake, _, changes = _lifecycle_result(agent, expected)
        _patch_mutation(monkeypatch, fake)
        with _harness(monkeypatch, _HarnessOptions(org_id=org_id)) as harness:
            proof = harness.mint_step_up(f"operator.agent.{action}")
            response = harness.post(action, agent.id, _PostOptions(step_up=proof))
        assert response.status_code == 200
        assert response.json()["status"] == expected
        assert len(changes) == 1
