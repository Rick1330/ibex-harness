"""Real-PostgreSQL ADR-0104 idempotency reconciliation tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import (
    session_as_app,
    session_as_idempotency_reconcile,
)
from app.idempotency_reconcile import (
    ReconcileCandidate,
    ReconcileConfig,
    ReconcileDecision,
    run_reconcile_batch,
)
from app.retention import SqlAlchemyRetentionStore
from tests.integration.idempotency_reconcile_postgres_support import (
    LedgerSeed,
    _sql,
    delete_org_seed,
    fetch_ledger,
    make_due,
    seed_ledger_row,
    seed_org_agent,
)
from tests.integration.retention_legal_hold_support import (
    clear_legal_hold,
    delete_legal_hold,
    seed_legal_hold,
)

pytestmark = pytest.mark.integration

_PERMISSION_DENIED = "permission denied|42501|InsufficientPrivilege"
_CLAIM_CALL = (
    "SELECT * FROM ibex_core.idempotency_reconcile_claim("
    "CAST(ARRAY['memory.create'] AS text[]), 1, 60.0, 5)"
)


async def _schema_present(factory: async_sessionmaker[AsyncSession]) -> bool:
    async with factory() as session:
        return bool(
            await session.scalar(
                _sql(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM pg_proc p"
                    " JOIN pg_namespace n ON n.oid = p.pronamespace"
                    " WHERE n.nspname = 'ibex_core'"
                    " AND p.proname = 'idempotency_reconcile_claim')"
                )
            )
        )


@pytest_asyncio.fixture(autouse=True)
async def reconcile_schema(
    owner_factory: async_sessionmaker[AsyncSession],
) -> None:
    if not await _schema_present(owner_factory):
        pytest.skip("migration 000099 not applied")


def _now() -> datetime:
    return datetime.now(UTC)


def _expired_claim(
    org_id: UUID, agent_id: UUID, key: str, scope: str = "memory.create"
) -> LedgerSeed:
    return LedgerSeed(
        org_id=org_id,
        agent_id=agent_id,
        key=key,
        state="claimed",
        operation_scope=scope,
        lease_expires_at=_now() - timedelta(minutes=5),
    )


@dataclass(frozen=True, slots=True)
class _DueRow:
    key: str
    attempts: int
    scope: str = "memory.create"


def _due_reconciling(org_id: UUID, agent_id: UUID, row: _DueRow) -> LedgerSeed:
    return LedgerSeed(
        org_id=org_id,
        agent_id=agent_id,
        key=row.key,
        state="reconciling",
        operation_scope=row.scope,
        reconcile_attempts=row.attempts,
        reconcile_next_attempt_at=_now() - timedelta(minutes=1),
    )


async def _seed_and_reconcile(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    seed: LedgerSeed,
    config: ReconcileConfig,
) -> tuple[dict[str, int], dict[str, object] | None]:
    await seed_ledger_row(owner_factory, seed)
    report = await run_reconcile_batch(worker_factory, config)
    return report, await fetch_ledger(owner_factory, seed.org_id, seed.key)


@pytest.mark.asyncio
async def test_expired_claims_are_released_for_registered_scopes(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    org, agent = await seed_org_agent(owner_factory)
    try:
        keys = ("mem-release", "mgmt-release")
        await seed_ledger_row(
            owner_factory, _expired_claim(org, agent, keys[0], "memory.create")
        )
        await seed_ledger_row(
            owner_factory,
            _expired_claim(org, agent, keys[1], "management.agent.mutation"),
        )
        report = await run_reconcile_batch(
            worker_factory, ReconcileConfig(jitter=0.0)
        )
        for key in keys:
            assert await fetch_ledger(owner_factory, org, key) is None
        assert report["claimed"] >= 2
        assert report["released"] >= 2
        assert report["error"] == 0
    finally:
        await delete_org_seed(owner_factory, org, agent)


@pytest.mark.asyncio
async def test_legal_hold_defers_release_until_cleared(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    org, agent = await seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    try:
        hold_id = await seed_legal_hold(owner_factory, org)
        await seed_ledger_row(owner_factory, _expired_claim(org, agent, "held-claim"))
        await run_reconcile_batch(worker_factory, ReconcileConfig(jitter=0.0))
        row = await fetch_ledger(owner_factory, org, "held-claim")
        assert row is not None
        assert row["state"] in {"claimed", "reconciling"}
        await clear_legal_hold(owner_factory, hold_id)
        await make_due(owner_factory, org, "held-claim")
        await run_reconcile_batch(worker_factory, ReconcileConfig(jitter=0.0))
        assert await fetch_ledger(owner_factory, org, "held-claim") is None
    finally:
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await delete_org_seed(owner_factory, org, agent)


@dataclass(frozen=True, slots=True)
class _OutcomeCase:
    key: str
    attempts: int
    decision: ReconcileDecision
    expect_state: str
    expect_last_error: str
    expect_reason: str | None
    expect_next_attempt: bool
    expect_hook_calls: int
    report_field: str
    max_attempts: int | None = None
    jitter: float | None = None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _OutcomeCase(
                key="retry-1",
                attempts=1,
                decision=ReconcileDecision.retry(error="transient failure"),
                expect_state="reconciling",
                expect_last_error="transient failure",
                expect_reason=None,
                expect_next_attempt=True,
                expect_hook_calls=1,
                report_field="retried",
                jitter=0.0,
            ),
            id="retry-redecision-schedules-backoff",
        ),
        pytest.param(
            _OutcomeCase(
                key="exhausted",
                attempts=6,
                decision=ReconcileDecision.release(),
                expect_state="failed_terminal",
                expect_last_error="attempts_exhausted",
                expect_reason="attempts_exhausted",
                expect_next_attempt=False,
                expect_hook_calls=0,
                report_field="terminal",
                max_attempts=5,
            ),
            id="attempt-exhaustion-terminal-without-hook",
        ),
    ],
)
async def test_reconcile_redecision_outcomes(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    case: _OutcomeCase,
) -> None:
    org, agent = await seed_org_agent(owner_factory)
    try:
        calls: list[ReconcileCandidate] = []

        def _hook(candidate: ReconcileCandidate) -> ReconcileDecision:
            calls.append(candidate)
            return case.decision

        config_kwargs: dict[str, Any] = {"hooks": {"memory.create": _hook}}
        if case.max_attempts is not None:
            config_kwargs["max_attempts"] = case.max_attempts
        if case.jitter is not None:
            config_kwargs["jitter"] = case.jitter
        report, row = await _seed_and_reconcile(
            owner_factory,
            worker_factory,
            _due_reconciling(org, agent, _DueRow(case.key, attempts=case.attempts)),
            ReconcileConfig(**config_kwargs),
        )
        assert len(calls) == case.expect_hook_calls
        assert row is not None
        assert row["state"] == case.expect_state
        assert row["reconcile_last_error"] == case.expect_last_error
        if case.expect_reason is not None:
            assert row["reconcile_reason"] == case.expect_reason
        if case.expect_next_attempt:
            assert row["reconcile_next_attempt_at"] > _now()
        assert report[case.report_field] >= 1
    finally:
        await delete_org_seed(owner_factory, org, agent)


@pytest.mark.asyncio
async def test_release_fence_rejects_wrong_version(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    org, agent = await seed_org_agent(owner_factory)
    try:
        await seed_ledger_row(
            owner_factory,
            _due_reconciling(
                org, agent, _DueRow("fence", attempts=1, scope="test.fence")
            ),
        )
        claim = _sql(
            "SELECT id, version FROM ibex_core.idempotency_reconcile_claim("
            "CAST(ARRAY['test.fence'] AS text[]), 1, 60.0, 5)"
        )
        async with session_as_idempotency_reconcile(worker_factory) as session:
            row = (await session.execute(claim)).mappings().one()
        params = {"id": row["id"], "org_id": org, "version": int(row["version"])}
        release = _sql(
            "SELECT ibex_core.idempotency_reconcile_release(:id, :org_id, :version)"
        )
        async with session_as_idempotency_reconcile(worker_factory) as session:
            stale = await session.scalar(
                release, params | {"version": params["version"] + 1}
            )
        assert stale == "stale"
        assert await fetch_ledger(owner_factory, org, "fence") is not None
        async with session_as_idempotency_reconcile(worker_factory) as session:
            deleted = await session.scalar(release, params)
        assert deleted == "deleted"
        assert await fetch_ledger(owner_factory, org, "fence") is None
    finally:
        await delete_org_seed(owner_factory, org, agent)


@pytest.mark.asyncio
async def test_reconcile_role_is_least_privilege(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with owner_factory() as session:
        members = list(
            await session.scalars(
                _sql(
                    "SELECT r.rolname::text FROM pg_auth_members m"
                    " JOIN pg_roles r ON r.oid = m.member"
                    " JOIN pg_roles g ON g.oid = m.roleid"
                    " WHERE g.rolname = 'ibex_idempotency_reconcile'"
                )
            )
        )
    assert set(members) == {"ibex_worker"}
    async with worker_factory() as session:
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await session.execute(_sql(_CLAIM_CALL))
    async with session_as_app(worker_factory) as session:
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await session.execute(_sql(_CLAIM_CALL))
    async with session_as_idempotency_reconcile(worker_factory) as session:
        rows = (await session.execute(_sql(_CLAIM_CALL))).mappings().all()
        assert isinstance(rows, list)
    async with session_as_idempotency_reconcile(worker_factory) as session:
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await session.execute(
                _sql("SELECT 1 FROM ibex_core.idempotency_ledger LIMIT 1")
            )


@pytest.mark.asyncio
async def test_scope_filter_leaves_other_operations_untouched(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    first_org, first_agent = await seed_org_agent(owner_factory)
    second_org, second_agent = await seed_org_agent(owner_factory)
    try:
        await seed_ledger_row(
            owner_factory,
            _expired_claim(first_org, first_agent, "memory-scope", "memory.create"),
        )
        await seed_ledger_row(
            owner_factory,
            _expired_claim(second_org, second_agent, "chat-scope", "chat.completion"),
        )
        await run_reconcile_batch(worker_factory, ReconcileConfig(jitter=0.0))
        assert await fetch_ledger(owner_factory, first_org, "memory-scope") is None
        chat = await fetch_ledger(owner_factory, second_org, "chat-scope")
        assert chat is not None
        assert chat["state"] == "claimed"
    finally:
        await delete_org_seed(owner_factory, first_org, first_agent)
        await delete_org_seed(owner_factory, second_org, second_agent)


@pytest.mark.asyncio
async def test_terminal_retention_is_hold_aware(
    owner_factory: async_sessionmaker[AsyncSession],
    capability_worker_dsn: str,
) -> None:
    held_org, held_agent = await seed_org_agent(owner_factory)
    swept_org, swept_agent = await seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    store = SqlAlchemyRetentionStore(capability_worker_dsn)
    old = _now() - timedelta(days=31)
    try:
        hold_id = await seed_legal_hold(owner_factory, held_org)
        for org, agent, key in (
            (held_org, held_agent, "held-terminal"),
            (swept_org, swept_agent, "swept-terminal"),
        ):
            await seed_ledger_row(
                owner_factory,
                LedgerSeed(
                    org_id=org,
                    agent_id=agent,
                    key=key,
                    state="failed_terminal",
                    operation_scope="memory.create",
                    updated_at=old,
                ),
            )
        cutoff = _now() - timedelta(days=30)
        first = await store.delete_terminal_ledger(cutoff)
        assert first >= 1
        assert await fetch_ledger(owner_factory, held_org, "held-terminal") is not None
        assert await fetch_ledger(owner_factory, swept_org, "swept-terminal") is None
        await clear_legal_hold(owner_factory, hold_id)
        await store.delete_terminal_ledger(cutoff)
        assert await fetch_ledger(owner_factory, held_org, "held-terminal") is None
    finally:
        await store.aclose()
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await delete_org_seed(owner_factory, held_org, held_agent)
        await delete_org_seed(owner_factory, swept_org, swept_agent)
