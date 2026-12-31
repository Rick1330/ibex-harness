"""Real-PostgreSQL dispatcher tests for ADR-0105 enqueue outbox slice 2."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_purge_org
from app.enqueue_dispatch import DISPATCH_OUTCOMES
from app.enqueue_outbox import enqueue_response_body
from app.tasks.org_deletion import _stage_postgres
from tests.integration.enqueue_outbox_postgres_support import (
    TURN_TEXT,
    FakePublisher,
    age_updated_at,
    begin_delivery,
    claim_pending,
    claim_request,
    cleanup_tenant,
    commit_tenant_request,
    dispatch_once,
    expire_lease,
    fetch_outbox,
    force_poison,
    insert_outbox_row,
    make_due,
    make_payload,
    mark_org_cancelled,
    mark_org_deleted,
    outbox_rows,
    outbox_schema_present,
    outbox_seed,
    prune_poison_at,
    requeue_poison,
    seed_tenant,
    sql,
)
from tests.integration.retention_legal_hold_support import (
    clear_legal_hold,
    seed_legal_hold,
)

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture(autouse=True)
async def outbox_schema(
    migrated_postgres: str,
    owner_factory: async_sessionmaker[AsyncSession],
) -> None:
    del migrated_postgres
    if not await outbox_schema_present(owner_factory):
        pytest.skip("migration 000102 outbox/lookup function not applied")


@pytest.mark.asyncio
async def test_dispatch_failure_sanitizes_error_backs_off_then_acks(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    tenant = await seed_tenant(owner_factory)
    key = "private-dedupe-key"
    try:
        _, _, record, _body = await commit_tenant_request(
            worker_factory, tenant, key
        )
        secret = f"{TURN_TEXT} {key} {record.task_id}"
        publisher = FakePublisher(lambda: RuntimeError(secret))
        with caplog.at_level(logging.DEBUG):
            out = await dispatch_once(worker_factory, publisher)
        assert set(out) == set(DISPATCH_OUTCOMES)
        assert all(isinstance(value, int) for value in out.values())
        assert out["claimed"] == 1
        assert out["failed"] == 1
        assert out["dispatched"] == 0
        assert out["poisoned"] == 0

        row = await fetch_outbox(owner_factory, record.task_id)
        assert row is not None
        assert row["status"] == "failed"
        assert row["attempts"] == 1
        assert row["locked_until"] is None
        assert row["last_error"] == "publish_failed:RuntimeError"
        assert len(row["last_error"]) <= 256
        for sensitive in (TURN_TEXT, key, str(record.task_id)):
            assert sensitive not in row["last_error"]
            assert sensitive not in caplog.text
        assert (row["available_at"] - row["updated_at"]).total_seconds() >= 30.0

        await make_due(owner_factory, record.task_id)
        success = FakePublisher()
        retried = await dispatch_once(worker_factory, success)
        assert retried["claimed"] == 1
        assert retried["dispatched"] == 1
        assert retried["failed"] == 0
        assert len(success.calls) == 1
        called_kwargs, called_task_id = success.calls[0]
        assert called_task_id == str(record.task_id)
        assert called_kwargs == make_payload(tenant)
        assert await fetch_outbox(owner_factory, record.task_id) is None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_repeated_failures_poison_at_attempt_eight(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    try:
        _, _, record, _body = await commit_tenant_request(
            worker_factory, tenant, "poison-key"
        )
        publisher = FakePublisher(lambda: RuntimeError("broker down"))
        for attempt in range(1, 9):
            if attempt > 1:
                await make_due(owner_factory, record.task_id)
            out = await dispatch_once(worker_factory, publisher)
            expected = "poisoned" if attempt == 8 else "failed"
            assert out[expected] == 1, attempt
        row = await fetch_outbox(owner_factory, record.task_id)
        assert row is not None
        assert row["status"] == "poison"
        assert row["attempts"] == 8
        assert row["locked_until"] is None
        assert row["last_error"] == "publish_failed:RuntimeError"
        assert len(publisher.calls) == 8
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_prune_poison_respects_floor_and_legal_hold(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(
        tenant,
        "poison-retention",
        status="poison",
        attempts=8,
        last_error="publish_failed:RuntimeError",
    )
    try:
        await insert_outbox_row(owner_factory, seed)
        cutoff = datetime.now(UTC)
        assert await prune_poison_at(worker_factory, cutoff) == 0
        assert await fetch_outbox(owner_factory, seed.task_id) is not None

        await age_updated_at(owner_factory, seed.task_id, days=31)
        hold_id = await seed_legal_hold(owner_factory, tenant.org_id)
        assert await prune_poison_at(worker_factory, cutoff) == 0
        assert await fetch_outbox(owner_factory, seed.task_id) is not None
        await clear_legal_hold(owner_factory, hold_id)
        assert await prune_poison_at(worker_factory, cutoff) == 1
        assert await fetch_outbox(owner_factory, seed.task_id) is None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_requeue_poison_dispatches_while_lookup_replays(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "requeue-key", "a" * 64
    try:
        ledger, outbox, record, body = await commit_tenant_request(
            worker_factory, tenant, key, request_hash
        )
        await force_poison(owner_factory, record.task_id)
        assert await requeue_poison(
            worker_factory, record.task_id, tenant.org_id
        ) is True
        row = await fetch_outbox(owner_factory, record.task_id)
        assert row is not None
        assert row["status"] == "pending"
        assert row["attempts"] == 0
        assert row["locked_until"] is None
        assert row["last_error"] == "publish_failed:RuntimeError"

        lookup = await outbox.lookup(tenant.org_id, tenant.agent_id, key)
        assert lookup is not None
        assert lookup.task_id == record.task_id
        assert lookup.status == "pending"
        assert enqueue_response_body(lookup.task_id) == body
        replay = await ledger.claim(claim_request(tenant, key, request_hash))
        assert replay.kind == "replay"
        assert replay.status == 202
        assert replay.response == body

        publisher = FakePublisher()
        out = await dispatch_once(worker_factory, publisher)
        assert out["dispatched"] == 1
        assert len(publisher.calls) == 1
        assert publisher.calls[0][1] == str(record.task_id)
        assert await fetch_outbox(owner_factory, record.task_id) is None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_expired_in_flight_lease_is_reclaimed_with_incremented_attempts(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(tenant, "lease-key")
    try:
        await insert_outbox_row(owner_factory, seed)
        first = await claim_pending(worker_factory, limit=1)
        assert [row["task_id"] for row in first] == [seed.task_id]
        assert first[0]["attempts"] == 1
        await expire_lease(owner_factory, seed.task_id)
        reclaimed = await claim_pending(worker_factory, limit=1)
        assert [row["task_id"] for row in reclaimed] == [seed.task_id]
        assert reclaimed[0]["attempts"] == 2
        row = await fetch_outbox(owner_factory, seed.task_id)
        assert row is not None
        assert row["status"] == "in_flight"
        assert row["attempts"] == 2
        assert row["locked_until"] is not None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_expired_in_flight_at_attempt_eight_is_swept_to_poison(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(
        tenant,
        "lease-max-key",
        status="in_flight",
        attempts=8,
        locked_until=datetime.now(UTC) - timedelta(minutes=1),
    )
    try:
        await insert_outbox_row(owner_factory, seed)
        claimed = await claim_pending(worker_factory, limit=1)
        assert claimed == []
        row = await fetch_outbox(owner_factory, seed.task_id)
        assert row is not None
        assert row["status"] == "poison"
        assert row["attempts"] == 8
        assert row["locked_until"] is None
        assert row["last_error"] == "lease_expired"
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_claim_pending_skips_row_locked_by_another_transaction(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(tenant, "locked-key")
    try:
        await insert_outbox_row(owner_factory, seed)
        async with owner_factory() as locker, locker.begin():
            await locker.execute(
                sql(
                    "SELECT task_id FROM ibex_core.worker_enqueue_outbox "
                    "WHERE task_id = :task_id FOR UPDATE"
                ),
                {"task_id": seed.task_id},
            )
            locked_out = await claim_pending(worker_factory, limit=1)
            assert locked_out == []
        claimed = await claim_pending(worker_factory, limit=1)
        assert [row["task_id"] for row in claimed] == [seed.task_id]
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_begin_delivery_deletes_rows_for_inactive_orgs(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    deleted = await seed_tenant(owner_factory)
    cancelled = await seed_tenant(owner_factory)
    try:
        await mark_org_deleted(owner_factory, deleted.org_id)
        await mark_org_cancelled(owner_factory, cancelled.org_id)
        for tenant in (deleted, cancelled):
            key = f"inactive-{tenant.org_id.hex[:8]}"
            seed = outbox_seed(tenant, key)
            await insert_outbox_row(owner_factory, seed)
            assert await begin_delivery(
                worker_factory, seed.task_id, tenant.org_id, attempts=1
            ) is False
            assert await fetch_outbox(owner_factory, seed.task_id) is None
    finally:
        await cleanup_tenant(owner_factory, deleted)
        await cleanup_tenant(owner_factory, cancelled)


@pytest.mark.asyncio
async def test_begin_delivery_defers_cleanup_under_legal_hold(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(tenant, "held-inactive-key")
    try:
        await mark_org_deleted(owner_factory, tenant.org_id)
        await insert_outbox_row(owner_factory, seed)
        hold_id = await seed_legal_hold(owner_factory, tenant.org_id)
        assert await begin_delivery(
            worker_factory, seed.task_id, tenant.org_id, attempts=1
        ) is False
        assert await fetch_outbox(owner_factory, seed.task_id) is not None
        await clear_legal_hold(owner_factory, hold_id)
        assert await begin_delivery(
            worker_factory, seed.task_id, tenant.org_id, attempts=1
        ) is False
        assert await fetch_outbox(owner_factory, seed.task_id) is None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_org_deletion_purge_removes_outbox_and_dispatcher_sees_none(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(tenant, "purge-key")
    try:
        await insert_outbox_row(owner_factory, seed)
        async with session_as_purge_org(worker_factory, str(tenant.org_id)) as session:
            await _stage_postgres(session, org_id=str(tenant.org_id))
        assert await outbox_rows(owner_factory, tenant.org_id) == []
        publisher = FakePublisher()
        out = await dispatch_once(worker_factory, publisher)
        assert out["claimed"] == 0
        assert out["dispatched"] == 0
        assert publisher.calls == []
    finally:
        await cleanup_tenant(owner_factory, tenant)
