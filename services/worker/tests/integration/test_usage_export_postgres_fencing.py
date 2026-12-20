"""Retry, fencing, and lock-ordering PostgreSQL tests for ADR-0101."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import budget_ledger as budget_ledger_mod
from app.budget_ledger import (
    BudgetLedgerClaimClosedError,
    _AsyncBudgetLedger,
)
from app.db import (
    session_as_purge_org,
    session_as_usage_export,
    session_unpinned,
)
from app.tasks.org_deletion import _stage_postgres
from app.usage_export import deliver_pending_usage_events
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _claim,
    _cleanup_org,
    _FakeCHClient,
    _lock_waiter_seen,
    _outbox_rows,
    _seed_full_org,
    _sql,
)

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_delivery_max_attempts_and_validation_poison(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox "
                    "SET status = 'failed', attempts = 7, available_at = NOW() - interval '1 minute' "
                    "WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )
        fake = _FakeCHClient([503])
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake,  # type: ignore[arg-type]
        )
        assert out["poisoned"] == 1
        row = (await _outbox_rows(owner_factory, org_id))[0]
        assert row["status"] == "poison"
        assert row["attempts"] == 8
        assert row["last_error"] == "clickhouse_status_503"
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)

    org2, agent2 = await _seed_full_org(owner_factory)
    try:
        ledger2 = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim2 = await _claim(ledger2, org2, agent2)
        assert claim2 is not None
        assert await ledger2.finalize(claim2, input_tokens=100, output_tokens=200) == "complete"
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox SET provider = ' ' WHERE org_id = :org_id"
                ),
                {"org_id": org2},
            )
        fake2 = _FakeCHClient([200])
        out2 = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake2,  # type: ignore[arg-type]
        )
        assert out2["poisoned"] == 1
        assert fake2.calls == []
        row2 = (await _outbox_rows(owner_factory, org2))[0]
        assert row2["status"] == "poison"
        assert row2["last_error"] == "validation_error"
    finally:
        await _cleanup_org(owner_factory, org2, agent2)


@pytest.mark.asyncio
async def test_delivery_stale_lease_and_attempt_fencing(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        row = (await _outbox_rows(owner_factory, org_id))[0]
        event_id = row["event_id"]
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox "
                    "SET status = 'in_flight', attempts = 1, "
                    "locked_until = NOW() + interval '10 minutes' WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )
        async with session_as_usage_export(worker_factory) as session:
            for sql, params in (
                ("SELECT ibex_core.usage_export_outbox_begin_delivery(:e,:o,99)", {"e": event_id, "o": org_id}),
                ("SELECT ibex_core.usage_export_outbox_ack_delivered(:e,:o,99)", {"e": event_id, "o": org_id}),
                (
                    "SELECT ibex_core.usage_export_outbox_mark_failure(:e,:o,99,'failed',1,'x')",
                    {"e": event_id, "o": org_id},
                ),
            ):
                result = await session.execute(_sql(sql), params)
                assert not bool(result.scalar_one())
        assert len(await _outbox_rows(owner_factory, org_id)) == 1
        fake = _FakeCHClient([200])
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake,  # type: ignore[arg-type]
        )
        assert out == {"delivered": 0, "failed": 0, "poisoned": 0, "skipped": 0, "pruned_poison": 0}
        assert fake.calls == []
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox "
                    "SET locked_until = NOW() - interval '1 minute' WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake,  # type: ignore[arg-type]
        )
        assert out["delivered"] == 1
        assert len(fake.calls) == 1
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_finalize_and_org_deletion_serialize_on_org_auth_lock(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        locked = asyncio.Event()
        release = asyncio.Event()
        paused = {"done": False}
        real_ctx = budget_ledger_mod.session_as_app_org

        @asynccontextmanager
        async def gated(factory, org):
            async with real_ctx(factory, org) as inner:
                class _PausingSession:
                    async def execute(self, statement, params=None):
                        result = await inner.execute(statement, params)
                        if (
                            not paused["done"]
                            and str(statement).strip()
                            == budget_ledger_mod._USAGE_EXPORT_ORG_LOCK_SQL.strip()
                        ):
                            paused["done"] = True
                            locked.set()
                            await release.wait()
                        return result

                    def __getattr__(self, name):
                        return getattr(inner, name)

                yield _PausingSession()

        monkeypatch.setattr(budget_ledger_mod, "session_as_app_org", gated)
        finalize_task = asyncio.create_task(
            ledger.finalize(claim, input_tokens=100, output_tokens=200)
        )
        await asyncio.wait_for(locked.wait(), timeout=5)
        purge_started = asyncio.Event()
        purge_state = {"locked": False}

        async def purge() -> None:
            async with session_as_purge_org(worker_factory, str(org_id)) as session:
                purge_started.set()
                await session.execute(
                    _sql("SELECT pg_advisory_xact_lock(hashtext(CAST(:org_id AS text)))"),
                    {"org_id": str(org_id)},
                )
                purge_state["locked"] = True
                await _stage_postgres(session, org_id=str(org_id))

        purge_task = asyncio.create_task(purge())
        await asyncio.wait_for(purge_started.wait(), timeout=5)
        assert await _lock_waiter_seen(owner_factory, "%pg_advisory_xact_lock%"), (
            "org deletion must block on the finalize org lock"
        )
        assert not purge_state["locked"], "org deletion must wait for finalize org lock"
        release.set()
        assert await asyncio.wait_for(finalize_task, timeout=5) == "complete"
        await asyncio.wait_for(purge_task, timeout=5)
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        monkeypatch.setattr(budget_ledger_mod, "session_as_app_org", budget_ledger_mod.session_as_app_org)


@pytest.mark.asyncio
async def test_finalize_waits_for_org_deletion_lock_and_leaves_no_orphan(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        purge_locked = asyncio.Event()
        release_purge = asyncio.Event()

        async def purge() -> None:
            async with session_as_purge_org(worker_factory, str(org_id)) as session:
                await session.execute(
                    _sql("SELECT pg_advisory_xact_lock(hashtext(CAST(:org_id AS text)))"),
                    {"org_id": str(org_id)},
                )
                await _stage_postgres(session, org_id=str(org_id))
                purge_locked.set()
                await release_purge.wait()

        purge_task = asyncio.create_task(purge())
        await asyncio.wait_for(purge_locked.wait(), timeout=5)
        finalize_task = asyncio.create_task(
            ledger.finalize(claim, input_tokens=100, output_tokens=200)
        )
        assert await _lock_waiter_seen(owner_factory, "%pg_advisory_xact_lock%"), (
            "finalize must block on the org deletion lock"
        )
        assert not finalize_task.done(), "finalize must wait for org deletion lock"
        release_purge.set()
        await asyncio.wait_for(purge_task, timeout=5)
        with pytest.raises(BudgetLedgerClaimClosedError):
            await asyncio.wait_for(finalize_task, timeout=5)
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_begin_delivery_waits_for_org_deletion_lock(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        locked = asyncio.Event()
        release = asyncio.Event()

        async def purge() -> None:
            async with session_as_purge_org(worker_factory, str(org_id)) as session:
                await session.execute(
                    _sql("SELECT pg_advisory_xact_lock(hashtext(CAST(:org_id AS text)))"),
                    {"org_id": str(org_id)},
                )
                locked.set()
                await release.wait()
                await _stage_postgres(session, org_id=str(org_id))

        purge_task = asyncio.create_task(purge())
        await asyncio.wait_for(locked.wait(), timeout=5)
        fake = _FakeCHClient([200])
        delivery_task = asyncio.create_task(
            deliver_pending_usage_events(
                session_factory=worker_factory,
                clickhouse_dsn="clickhouse://localhost:8123/ibex",
                client=fake,  # type: ignore[arg-type]
            )
        )
        assert await _lock_waiter_seen(
            owner_factory, "%usage_export_outbox_begin_delivery%"
        ), "delivery must block on the org deletion lock"
        assert not delivery_task.done()
        assert fake.calls == []
        release.set()
        await asyncio.wait_for(purge_task, timeout=5)
        out = await asyncio.wait_for(delivery_task, timeout=5)
        assert out["delivered"] == 0
        assert out["skipped"] == 1
        assert fake.calls == []
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)
