"""Gateway-level policy snapshot isolation against live PostgreSQL (GAP-009)."""

from __future__ import annotations

import pytest
from authclient.permissions import (
    OPERATOR_METADATA_READ,
    OPERATOR_REDACTED_READ,
)
from mcp_gateway import (
    EnforcerOptions,
    GatewayEnforcer,
    GatewayPrincipal,
    InMemoryAuditEmitter,
    NotFoundError,
    PermissionDeniedError,
)

from app.access_token import set_access_token
from app.policy import PolicySnapshotPolicyEvaluator
from app.policy_snapshot import (
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
    parse_policy_key_set_json,
)
from app.tools import ToolDispatcher, build_registry
from tests.integration.conftest import Seeded
from tests.policy_snapshot_support import (
    StaticSnapshotFetcher,
    envelope_for_principal,
    public_keys_json,
)

pytestmark = pytest.mark.integration

TOKEN_A = "tok-integration-org-a"
SCOPES = OPERATOR_METADATA_READ | OPERATOR_REDACTED_READ


def _evaluator(
    principal: GatewayPrincipal,
    *,
    mint=None,
) -> tuple[PolicySnapshotPolicyEvaluator, StaticSnapshotFetcher]:
    verifier = PolicySnapshotVerifier(
        PolicySnapshotVerifierConfig(keys=parse_policy_key_set_json(public_keys_json()))
    )
    fetcher = StaticSnapshotFetcher({TOKEN_A: principal}, mint=mint)
    return PolicySnapshotPolicyEvaluator(verifier=verifier, fetcher=fetcher), fetcher


@pytest.mark.asyncio
async def test_snapshot_authorized_read_persists_rich_audit_and_blocks_cross_tenant(
    dispatcher: ToolDispatcher, seeded: Seeded
) -> None:
    principal = GatewayPrincipal(
        org_id=seeded.org_a,
        permissions=SCOPES,
        agent_id=seeded.agent_a,
        principal_id="user-integration",
        token_id="token-integration",
    )
    evaluator, fetcher = _evaluator(principal)
    audit = InMemoryAuditEmitter()
    enforcer = GatewayEnforcer(
        build_registry(),
        dispatcher,
        options=EnforcerOptions(policy=evaluator, audit=audit),
    )
    set_access_token(TOKEN_A)
    try:
        own = await enforcer.invoke(
            principal, "session.get", {"session_id": str(seeded.session_a)}
        )
        assert own["session_id"] == str(seeded.session_a)
        allowed_event = audit.events[-1]
        assert allowed_event.success is True
        assert allowed_event.policy_source == "policy_snapshot"
        assert allowed_event.descriptor_hash.startswith("sha256:")
        assert allowed_event.scope == "operator.read"
        assert allowed_event.org_id == seeded.org_a
        row = allowed_event.as_clickhouse_row()
        assert row["policy_snapshot_id"] == allowed_event.policy_snapshot_id
        assert row["decision"] == "allow"

        with pytest.raises(NotFoundError):
            await enforcer.invoke(
                principal, "session.get", {"session_id": str(seeded.session_b)}
            )
        denied_event = audit.events[-1]
        assert denied_event.error_code == "not_found"
        assert denied_event.org_id == seeded.org_a
        # Both calls share one verified descriptor/caller binding, so the
        # snapshot is cached; arguments and resources are never part of policy.
        assert len(fetcher.calls) == 1
    finally:
        set_access_token(None)


@pytest.mark.asyncio
async def test_cross_tenant_snapshot_is_denied_before_touching_postgres(
    dispatcher: ToolDispatcher, seeded: Seeded
) -> None:
    principal = GatewayPrincipal(
        org_id=seeded.org_a,
        permissions=SCOPES,
        agent_id=seeded.agent_a,
        principal_id="user-integration",
        token_id="token-integration",
    )
    evaluator, _ = _evaluator(
        principal,
        mint=lambda _token, agent, p: envelope_for_principal(
            GatewayPrincipal(
                org_id=seeded.org_b,
                permissions=p.permissions,
                agent_id=seeded.agent_b,
                principal_id=p.principal_id,
                token_id=p.token_id,
            ),
            agent,
        ),
    )
    enforcer = GatewayEnforcer(
        build_registry(),
        dispatcher,
        options=EnforcerOptions(policy=evaluator),
    )
    set_access_token(TOKEN_A)
    try:
        with pytest.raises(PermissionDeniedError, match="policy snapshot org mismatch"):
            await enforcer.invoke(
                principal, "session.get", {"session_id": str(seeded.session_b)}
            )
    finally:
        set_access_token(None)
