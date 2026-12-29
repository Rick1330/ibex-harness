"""Unit tests for ledger-backed idempotency on agent management mutations."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from authclient.permissions import ADMIN
from fastapi import Response
from ibex_idempotency import KIND_IN_PROGRESS, ClaimOutcome, LedgerError

from app.auth.client import ValidateResult
from app.errors import ApiError
from app.services.agents import PendingRevocations
from tests.unit.idempotency_test_support import (
    _KEY_HEADER,
    _agent_response,
    _claim,
    _conflict,
    _in_progress,
    _ledger,
    _owned,
    _patch_agent,
    _patch_client,
    _replay,
    _run_patch,
    _terminal_failed,
)
from tests.unit.org_user_test_support import bearer_headers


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


def test_terminal_failed_claim_is_409_terminal_failure() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger(_terminal_failed(_claim(org_id, agent.id)))
    mutation = AsyncMock()
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_TERMINAL_FAILURE"
    assert "retry-after" not in response.headers
    mutation.assert_not_awaited()


def test_claim_passes_server_assigned_operation() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    ledger = _ledger(_owned(_claim(org_id, agent.id)))
    mutation = AsyncMock(return_value=agent)
    _run_patch(ledger=ledger, mutation=mutation)

    assert ledger.claim.await_args.args[0].operation == "management.agent.mutation"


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
    spec = call.args[2]
    assert spec.status == 200
    assert json.loads(spec.response)["id"] == str(agent.id)
    ledger.release.assert_not_awaited()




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
    spec = call.args[2]
    assert spec.status == 204
    assert spec.response == b""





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
