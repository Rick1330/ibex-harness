"""Unit tests for ledger-backed idempotency on agent management mutations."""

from __future__ import annotations

import json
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
    ClaimOutcome,
    ClaimToken,
    LedgerError,
)

from app.auth.client import ValidateResult
from app.errors import ApiError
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
    """Duck-typed ledger double: claim yields ``results``, finalize/release record."""
    return SimpleNamespace(
        claim=AsyncMock(side_effect=list(results)),
        finalize=AsyncMock(),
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
        opts, "app.routers.agents.agent_service.patch_agent", mutation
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
    ledger.finalize.assert_not_awaited()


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
    ledger.finalize.assert_not_awaited()


def test_successful_mutation_finalizes_the_claim() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    mutation = AsyncMock(return_value=agent)
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 200
    ledger.finalize.assert_awaited_once()
    call = ledger.finalize.await_args
    assert call.args == (claim,)
    assert call.kwargs["status"] == 200
    assert json.loads(call.kwargs["response"])["id"] == str(agent.id)
    ledger.release.assert_not_awaited()


def test_finalize_failure_after_commit_fails_closed_with_503() -> None:
    org_id = uuid4()
    agent = _agent_response(org_id=org_id)
    claim = _claim(org_id, agent.id)
    ledger = _ledger(_owned(claim))
    ledger.finalize = AsyncMock(side_effect=LedgerError("lost the claim"))
    mutation = AsyncMock(return_value=agent)
    _, _, response = _run_patch(ledger=ledger, mutation=mutation)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"
    mutation.assert_awaited_once()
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
            "app.routers.agents.agent_service.set_agent_status", new=lifecycle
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
