"""Real PostgreSQL tests for ADR-0101 durable worker usage export."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.budget_ledger import _AsyncBudgetLedger
from app.db import (
    session_as_purge_org,
    session_as_usage_export,
    session_unpinned,
)
from app.tasks.org_deletion import _stage_postgres
from app.usage_export import deliver_pending_usage_events
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _age_outbox_row,
    _claim,
    _cleanup_org,
    _FakeCHClient,
    _insert_late_outbox_row,
    _outbox_rows,
    _seed_full_org,
    _sql,
)

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_finalize_writes_one_durable_outbox_event_and_replays_idempotently(
    migrated_postgres: str, owner_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        rows = await _outbox_rows(owner_factory, org_id)
        assert len(rows) == 1
        row = rows[0]
        assert row["provider"] == "openai"
        assert row["model"] == "gpt-4o-mini"
        assert row["rate_card_version"] == "1"
        assert row["input_tokens"] == 100
        assert row["output_tokens"] == 200
        assert row["total_tokens"] == 300
        assert row["estimated_cost_cents"] == 7
        assert row["completeness"] == "complete"
        assert row["original_model"] is None
        assert row["fallback_model"] is None
        assert row["fallback_reason"] == ""
        assert row["request_id"] == str(row["event_id"])
        assert row["status"] == "pending"
        assert row["attempts"] == 0

        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        assert len(await _outbox_rows(owner_factory, org_id)) == 1
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_finalize_estimated_maps_to_partial(
    migrated_postgres: str, owner_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=0, output_tokens=0) == "estimated"
        row = (await _outbox_rows(owner_factory, org_id))[0]
        assert row["completeness"] == "partial"
        assert row["estimated_cost_cents"] == 7
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_legacy_null_claim_time_fields_settle_without_outbox_event(
    migrated_postgres: str, owner_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.budget_reservations SET provider = NULL, model = NULL, "
                    "rate_card_version = NULL WHERE organization_id = :org_id"
                ),
                {"org_id": org_id},
            )
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        assert await _outbox_rows(owner_factory, org_id) == []
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_delivery_retries_transient_poisons_permanent_and_prunes(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        fake = _FakeCHClient([503, 400])
        dsn = "clickhouse://localhost:8123/ibex"
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out["failed"] == 1
        row = (await _outbox_rows(owner_factory, org_id))[0]
        assert row["status"] == "failed"
        assert row["attempts"] == 1
        assert row["last_error"] == "clickhouse_status_503"
        assert row["locked_until"] is None
        assert row["available_at"] > row["updated_at"]
        calls_before = len(fake.calls)
        early = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert early == {
            "delivered": 0,
            "failed": 0,
            "poisoned": 0,
            "skipped": 0,
            "pruned_poison": 0,
        }
        assert len(fake.calls) == calls_before
        await _age_outbox_row(owner_factory, org_id, available=True)
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out["poisoned"] == 1
        row = (await _outbox_rows(owner_factory, org_id))[0]
        assert row["status"] == "poison"
        assert row["attempts"] == 2
        assert row["last_error"] == "clickhouse_status_400"
        async with session_as_usage_export(worker_factory) as session:
            protected = await session.execute(
                _sql("SELECT ibex_core.usage_export_outbox_prune_poison(NOW())")
            )
            assert int(protected.scalar_one()) == 0
        assert len(await _outbox_rows(owner_factory, org_id)) == 1
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out == {"delivered": 0, "failed": 0, "poisoned": 0, "skipped": 0, "pruned_poison": 0}
        await _age_outbox_row(owner_factory, org_id, available=False)
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out["pruned_poison"] == 1
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_delivery_retry_succeeds_after_backoff_elapses(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        fake = _FakeCHClient([503, 200])
        dsn = "clickhouse://localhost:8123/ibex"
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out["failed"] == 1
        row = (await _outbox_rows(owner_factory, org_id))[0]
        assert row["status"] == "failed"
        await _age_outbox_row(owner_factory, org_id, available=True)
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn=dsn,
            client=fake,  # type: ignore[arg-type]
        )
        assert out["delivered"] == 1
        assert len(fake.calls) == 2
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_org_deletion_removes_pending_and_in_flight_outbox_and_blocks_delivery(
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
                    "UPDATE ibex_core.usage_export_outbox SET status = 'in_flight', "
                    "attempts = 1, locked_until = NOW() + interval '10 minutes' "
                    "WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )
        await _insert_late_outbox_row(
            owner_factory, org_id=org_id, agent_id=agent_id
        )
        assert len(await _outbox_rows(owner_factory, org_id)) == 2
        async with session_as_purge_org(worker_factory, str(org_id)) as session:
            await _stage_postgres(session, org_id=str(org_id))
        assert await _outbox_rows(owner_factory, org_id) == []
        async with session_unpinned(owner_factory) as session:
            status = (
                await session.execute(
                    _sql("SELECT status, deleted_at FROM ibex_core.organizations WHERE id = :id"),
                    {"id": org_id},
                )
            ).first()
        assert status is not None
        assert status[0] == "cancelled"
        assert status[1] is not None

        fake = _FakeCHClient([200])
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake,  # type: ignore[arg-type]
        )
        assert out["delivered"] == 0
        assert out["skipped"] == 0
        assert fake.calls == []

        # A late pending row written after the purge is not claimed for a
        # cancelled org, and begin_delivery's inactive-org branch deletes it
        # without returning a deliverable event.
        late_event = await _insert_late_outbox_row(
            owner_factory, org_id=org_id, agent_id=agent_id
        )
        out = await deliver_pending_usage_events(
            session_factory=worker_factory,
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=fake,  # type: ignore[arg-type]
        )
        assert out == {"delivered": 0, "failed": 0, "poisoned": 0, "skipped": 0, "pruned_poison": 0}
        assert fake.calls == []
        late_rows = await _outbox_rows(owner_factory, org_id)
        assert len(late_rows) == 1
        assert late_rows[0]["status"] == "pending"
        async with session_as_usage_export(worker_factory) as session:
            begun = await session.execute(
                _sql(
                    "SELECT ibex_core.usage_export_outbox_begin_delivery("
                    ":event_id, :org_id, :attempts)"
                ),
                {"event_id": late_event, "org_id": org_id, "attempts": 1},
            )
            assert not bool(begun.scalar_one())
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)
