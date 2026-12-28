"""Conformance: the shared Python ledger on a real PostgreSQL ledger table.

These tests pin the ``request-idempotency-core.v1`` semantics that the Go ledger
(proxy/worker) and the Python ledger (worker enqueue + memory create) must both
honor on ``ibex_core.idempotency_ledger``:

* a fresh claim is ``owned``; ``finalize`` makes it replayable
* a reused key with a different request hash is a ``conflict``
* a live claim reports ``in_progress`` with a positive retry hint
* an expired lease may be reclaimed; the previous owner is fenced off
* ``release`` deletes the claim and the key becomes claimable again
* the row is scoped to ``(org, agent, key)`` and isolated by RLS
* a crash (claim committed, never finalized) recovers via lease reclaim
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import pytest
from ibex_idempotency import (
    KIND_CONFLICT,
    KIND_IN_PROGRESS,
    KIND_OWNED,
    KIND_REPLAY,
    FinalizeSpec,
    LedgerConflictError,
    LedgerInspection,
    LedgerValidationError,
    PostgresIdempotencyLedger,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _hash(seed: str) -> str:
    return (seed * 64)[:64]


@asynccontextmanager
async def _pinned_session(
    session_factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> AsyncIterator[AsyncSession]:
    """Open a transaction as ``ibex_app`` scoped to ``org_id``.

    The test DSN connects as the superuser, which would bypass RLS, so the
    non-superuser role is assumed and the org GUC set transaction-locally,
    matching the ledger's own org-scoped sessions.
    """
    async with session_factory() as session, session.begin():
        await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                "SET LOCAL ROLE ibex_app"
            )
        )
        await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                "SELECT set_config('app.current_org_id', :org, true)"
            ),
            {"org": str(org_id)},
        )
        yield session


@pytest.mark.asyncio
async def test_claim_finalize_replay(ledger, principal) -> None:
    org_id, agent_id = principal
    outcome = await ledger.claim(org_id=org_id, agent_id=agent_id, key="k", request_hash=_hash("a"))
    assert outcome.kind == KIND_OWNED
    assert outcome.claim is not None

    await ledger.finalize(outcome.claim, status=201, response=b'{"id":"m1"}')

    replay = await ledger.claim(org_id=org_id, agent_id=agent_id, key="k", request_hash=_hash("a"))
    assert replay.kind == KIND_REPLAY
    assert replay.status == 201
    assert replay.response == b'{"id":"m1"}'


@pytest.mark.asyncio
async def test_finalize_is_idempotent_fenced(ledger, principal) -> None:
    org_id, agent_id = principal
    outcome = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="k2", request_hash=_hash("a")
    )
    assert outcome.claim is not None
    await ledger.finalize(outcome.claim, status=200, response=b"{}")
    with pytest.raises(LedgerConflictError):
        await ledger.finalize(outcome.claim, status=200, response=b"{}")


@pytest.mark.asyncio
async def test_reused_key_with_different_body_conflicts(ledger, principal) -> None:
    org_id, agent_id = principal
    await ledger.claim(org_id=org_id, agent_id=agent_id, key="k3", request_hash=_hash("a"))
    outcome = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="k3", request_hash=_hash("b")
    )
    assert outcome.kind == KIND_CONFLICT


@pytest.mark.asyncio
async def test_live_claim_reports_in_progress(ledger, principal) -> None:
    org_id, agent_id = principal
    await ledger.claim(org_id=org_id, agent_id=agent_id, key="k4", request_hash=_hash("a"))
    outcome = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="k4", request_hash=_hash("a")
    )
    assert outcome.kind == KIND_IN_PROGRESS
    assert outcome.retry_after is not None
    assert outcome.retry_after >= 1


@pytest.mark.asyncio
async def test_release_reopens_key(ledger, principal) -> None:
    org_id, agent_id = principal
    outcome = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="k5", request_hash=_hash("a")
    )
    assert outcome.claim is not None
    await ledger.release(outcome.claim)
    with pytest.raises(LedgerConflictError):
        await ledger.release(outcome.claim)
    reclaimed = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="k5", request_hash=_hash("a")
    )
    assert reclaimed.kind == KIND_OWNED


@pytest.mark.asyncio
async def test_crash_replay_recovers_after_lease_expiry(
    session_factory: async_sessionmaker[AsyncSession], principal
) -> None:
    org_id, agent_id = principal
    # A short lease models a worker that crashed mid-flight.
    crashed = PostgresIdempotencyLedger(session_factory, lease_seconds=1.0)
    claim = await crashed.claim(
        org_id=org_id, agent_id=agent_id, key="crash", request_hash=_hash("c")
    )
    assert claim.kind == KIND_OWNED
    assert claim.claim is not None
    # No finalize: the process "dies" here. A restarted ledger reclaims the lease.
    await asyncio.sleep(1.5)

    restarted = PostgresIdempotencyLedger(session_factory, lease_seconds=30.0)
    recovered = await restarted.claim(
        org_id=org_id, agent_id=agent_id, key="crash", request_hash=_hash("c")
    )
    assert recovered.kind == KIND_OWNED
    assert recovered.claim is not None
    assert recovered.claim.version > claim.claim.version

    # The stale owner can no longer finalize; the new owner can, and replay works.
    with pytest.raises(LedgerConflictError):
        await crashed.finalize(claim.claim, status=200, response=b"stale")
    await restarted.finalize(recovered.claim, status=200, response=b'{"recovered":true}')
    replay = await restarted.claim(
        org_id=org_id, agent_id=agent_id, key="crash", request_hash=_hash("c")
    )
    assert replay.kind == KIND_REPLAY
    assert replay.response == b'{"recovered":true}'


@pytest.mark.asyncio
async def test_key_scope_is_per_org(ledger, principal, second_principal) -> None:
    org_a, agent_a = principal
    org_b, agent_b = second_principal
    hash_a = _hash("a")

    first = await ledger.claim(org_id=org_a, agent_id=agent_a, key="shared", request_hash=hash_a)
    second = await ledger.claim(org_id=org_b, agent_id=agent_b, key="shared", request_hash=hash_a)
    assert first.kind == KIND_OWNED
    assert second.kind == KIND_OWNED


@pytest.mark.asyncio
async def test_rls_hides_other_org_rows(
    session_factory: async_sessionmaker[AsyncSession], ledger, principal, second_principal
) -> None:
    org_a, agent_a = principal
    org_b, _ = second_principal
    await ledger.claim(org_id=org_a, agent_id=agent_a, key="rls", request_hash=_hash("a"))

    async with _pinned_session(session_factory, org_b) as session:
        visible = (
            await session.execute(
                text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                    "SELECT count(*) FROM ibex_core.idempotency_ledger "
                    "WHERE organization_id = :org_a"
                ),
                {"org_a": org_a},
            )
        ).scalar_one()
    assert visible == 0


@pytest.mark.asyncio
async def test_finalize_in_transaction_rejects_cross_tenant_session(
    session_factory: async_sessionmaker[AsyncSession],
    ledger,
    principal,
    second_principal,
) -> None:
    """A session pinned to org A cannot finalize org B's claim.

    The cross-tenant UPDATE matches no row under org A's RLS policy, so the
    ledger raises a conflict and org B's row stays ``claimed``. The same
    finalize from an org-B-pinned session commits and becomes replayable.
    """
    org_a, _ = principal
    org_b, agent_b = second_principal
    key = "cross-tenant-finalize"
    request_hash = _hash("e")
    owned = await ledger.claim(
        org_id=org_b, agent_id=agent_b, key=key, request_hash=request_hash
    )
    assert owned.kind == KIND_OWNED
    assert owned.claim is not None
    claim_b = owned.claim

    with pytest.raises(LedgerConflictError):
        async with _pinned_session(session_factory, org_a) as session_a:
            await ledger.finalize_in_transaction(
                session_a, claim_b, FinalizeSpec(status=200, response=b"cross-tenant")
            )

    untouched = await ledger.inspect_org(org_b)
    assert untouched.claimed == 1
    assert untouched.finalized == 0

    async with _pinned_session(session_factory, org_b) as session_b:
        await ledger.finalize_in_transaction(
            session_b, claim_b, FinalizeSpec(status=200, response=b'{"ok":true}')
        )

    replay = await ledger.claim(
        org_id=org_b, agent_id=agent_b, key=key, request_hash=request_hash
    )
    assert replay.kind == KIND_REPLAY
    assert replay.status == 200
    assert replay.response == b'{"ok":true}'


@pytest.mark.asyncio
async def test_finalize_in_transaction_prepare_runs_on_supplied_rls_session(
    session_factory: async_sessionmaker[AsyncSession],
    ledger,
    second_principal,
) -> None:
    """``prepare`` runs on the caller's org-pinned session and its bytes are stored."""
    org_b, agent_b = second_principal
    key = "in-tx-prepare"
    request_hash = _hash("f")
    owned = await ledger.claim(
        org_id=org_b, agent_id=agent_b, key=key, request_hash=request_hash
    )
    assert owned.kind == KIND_OWNED
    assert owned.claim is not None
    seen_org: list[str] = []

    async def prepare(session: AsyncSession) -> bytes:
        current_org = (
            await session.execute(
                text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                    "SELECT current_setting('app.current_org_id')"
                )
            )
        ).scalar_one()
        seen_org.append(str(current_org))
        return b'{"prepared":true}'

    async with _pinned_session(session_factory, org_b) as session:
        await ledger.finalize_in_transaction(
            session,
            owned.claim,
            FinalizeSpec(status=200, response=b"ignored", prepare=prepare),
        )

    assert seen_org == [str(org_b)]
    replay = await ledger.claim(
        org_id=org_b, agent_id=agent_b, key=key, request_hash=request_hash
    )
    assert replay.kind == KIND_REPLAY
    assert replay.status == 200
    assert replay.response == b'{"prepared":true}'


@pytest.mark.asyncio
async def test_unknown_agent_fails_closed(ledger, principal) -> None:
    org_id, _ = principal
    unknown_agent = uuid4()

    with pytest.raises(LedgerValidationError):
        await ledger.claim(org_id=org_id, agent_id=unknown_agent, key="fk", request_hash=_hash("a"))


@pytest.mark.asyncio
async def test_agent_scope_is_part_of_key(ledger, session_factory, principal) -> None:
    org_id, agent_id = principal
    async with session_factory() as session, session.begin():
        other_agent: UUID = (
            await session.execute(
                text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                    "INSERT INTO ibex_core.agents (org_id, name, slug) "
                    "VALUES (:org, 'second', :slug) RETURNING id"
                ),
                {"org": org_id, "slug": f"second-{org_id.hex[:8]}"},
            )
        ).scalar_one()

    first = await ledger.claim(
        org_id=org_id, agent_id=agent_id, key="agent-scope", request_hash=_hash("a")
    )
    second = await ledger.claim(
        org_id=org_id, agent_id=other_agent, key="agent-scope", request_hash=_hash("a")
    )
    assert first.kind == KIND_OWNED
    assert second.kind == KIND_OWNED


@pytest.mark.asyncio
async def test_inspect_org_classifies_states_and_isolates_tenants(
    session_factory: async_sessionmaker[AsyncSession], principal, second_principal
) -> None:
    """Inspection counts each state per org and never mutates the rows.

    Seeds all four buckets: a live claim, a finalized row, an expired claim
    (short lease + sleep), and a ``reconciling`` row inserted directly because
    no adapter writes that state. An active legal hold on org A is reported by
    inspection and stays invisible to org B.
    """
    org_a, agent_a = principal
    org_b, _agent_b = second_principal
    long_lease = PostgresIdempotencyLedger(session_factory, lease_seconds=120.0)
    short_lease = PostgresIdempotencyLedger(session_factory, lease_seconds=1.0)
    expected = LedgerInspection(claimed=2, claimed_expired=1, finalized=1, unsupported=1, held=True)
    try:
        await _seed_inspect_rows(
            session_factory,
            org_a=org_a,
            agent_a=agent_a,
            leases=(long_lease, short_lease),
        )
        await _assert_inspect_snapshots(long_lease, org_a=org_a, org_b=org_b, expected=expected)
    finally:
        await _delete_inspect_orgs(session_factory, (org_a, org_b))


async def _seed_inspect_rows(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    org_a: UUID,
    agent_a: UUID,
    leases: tuple[PostgresIdempotencyLedger, PostgresIdempotencyLedger],
) -> None:
    """Seed one row per inspectable bucket and an active legal hold on org A."""
    long_lease, short_lease = leases
    owned = await long_lease.claim(
        org_id=org_a, agent_id=agent_a, key="inspect-owned", request_hash=_hash("a")
    )
    assert owned.kind == KIND_OWNED
    done = await long_lease.claim(
        org_id=org_a, agent_id=agent_a, key="inspect-finalized", request_hash=_hash("b")
    )
    assert done.claim is not None
    await long_lease.finalize(done.claim, status=200, response=b"{}")
    expiring = await short_lease.claim(
        org_id=org_a, agent_id=agent_a, key="inspect-expiring", request_hash=_hash("c")
    )
    assert expiring.kind == KIND_OWNED
    await asyncio.sleep(1.5)
    async with session_factory() as session, session.begin():
        await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                "INSERT INTO ibex_core.idempotency_ledger "
                "(organization_id, agent_id, dedupe_key, request_hash, state) "
                "VALUES (:org, :agent, 'inspect-reconciling', :hash, 'reconciling')"
            ),
            {"org": org_a, "agent": agent_a, "hash": _hash("d")},
        )
        # An active hold (cleared_at IS NULL) on org A only.
        await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                "INSERT INTO ibex_core.legal_holds (org_id, reason, set_by) "
                "VALUES (:org, 'inspect hold', :set_by)"
            ),
            {"org": org_a, "set_by": uuid4()},
        )


async def _assert_inspect_snapshots(
    ledger: PostgresIdempotencyLedger,
    *,
    org_a: UUID,
    org_b: UUID,
    expected: LedgerInspection,
) -> None:
    assert await ledger.inspect_org(org_a) == expected
    # RLS plus the explicit predicate hide org A's rows from org B.
    assert await ledger.inspect_org(org_b) == LedgerInspection(
        claimed=0, claimed_expired=0, finalized=0, unsupported=0, held=False
    )
    # A second read returns the same counts: inspection does not mutate.
    assert await ledger.inspect_org(org_a) == expected


async def _delete_inspect_orgs(
    session_factory: async_sessionmaker[AsyncSession], org_ids: tuple[UUID, ...]
) -> None:
    """Remove the seeded rows in foreign-key order: holds before orgs."""
    statements = (
        "DELETE FROM ibex_core.legal_holds WHERE org_id = :org",
        "DELETE FROM ibex_core.idempotency_ledger WHERE organization_id = :org",
        "DELETE FROM ibex_core.agents WHERE org_id = :org",
        "DELETE FROM ibex_core.organizations WHERE id = :org",
    )
    async with session_factory() as session, session.begin():
        for org_id in org_ids:
            for statement in statements:
                await session.execute(
                    text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                        statement
                    ),
                    {"org": org_id},
                )
