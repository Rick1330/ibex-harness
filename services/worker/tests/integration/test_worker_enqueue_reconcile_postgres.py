"""Real-PostgreSQL ADR-0105 slice 3 enqueue reconcile-hook tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.idempotency_reconcile import ReconcileConfig, run_reconcile_batch
from tests.integration.enqueue_outbox_postgres_support import (
    Tenant,
    cleanup_tenant,
    commit_tenant_request,
    fetch_ledger,
    fetch_outbox,
    insert_outbox_row,
    outbox_rows,
    outbox_schema_present,
    outbox_seed,
    seed_tenant,
)
from tests.integration.idempotency_reconcile_postgres_support import (
    LedgerSeed,
    _sql,
    seed_ledger_row,
)

pytestmark = pytest.mark.integration


async def _reconcile_schema_present(
    factory: async_sessionmaker[AsyncSession],
) -> bool:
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
    if not await _reconcile_schema_present(owner_factory):
        pytest.skip("migration 000099 not applied")


@pytest_asyncio.fixture
async def outbox_schema(
    migrated_postgres: str,
    owner_factory: async_sessionmaker[AsyncSession],
) -> None:
    del migrated_postgres
    if not await outbox_schema_present(owner_factory):
        pytest.skip("migration 000102 outbox/lookup function not applied")


def _expired_claim(
    tenant: Tenant, key: str, scope: str
) -> LedgerSeed:
    return LedgerSeed(
        org_id=tenant.org_id,
        agent_id=tenant.agent_id,
        key=key,
        state="claimed",
        operation_scope=scope,
        lease_expires_at=datetime.now(UTC) - timedelta(minutes=5),
    )


@pytest.mark.asyncio
async def test_expired_enqueue_claim_without_outbox_is_released(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    outbox_schema: None,
) -> None:
    del outbox_schema
    tenant = await seed_tenant(owner_factory)
    try:
        await seed_ledger_row(
            owner_factory,
            _expired_claim(tenant, "enqueue-release", "worker.extraction.enqueue"),
        )
        report = await run_reconcile_batch(
            worker_factory, ReconcileConfig(jitter=0.0)
        )
        assert await fetch_ledger(owner_factory, tenant.org_id, "enqueue-release") is None
        assert await outbox_rows(owner_factory, tenant.org_id) == []
        assert report["claimed"] >= 1
        assert report["released"] >= 1
        assert report["error"] == 0
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_finalized_enqueue_row_with_outbox_is_not_claimed(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    outbox_schema: None,
) -> None:
    del outbox_schema
    tenant = await seed_tenant(owner_factory)
    key = "finalized-enqueue"
    try:
        _, _, record, body = await commit_tenant_request(
            worker_factory, tenant, key
        )
        before_outbox = await fetch_outbox(owner_factory, record.task_id)
        assert before_outbox is not None
        before_ledger = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert before_ledger is not None
        assert before_ledger["state"] == "finalized"
        assert before_ledger["status_code"] == 202
        assert bytes(before_ledger["response_payload"]) == body

        report = await run_reconcile_batch(
            worker_factory, ReconcileConfig(jitter=0.0)
        )
        assert report["error"] == 0
        after_ledger = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert after_ledger == before_ledger
        assert after_ledger is not None
        assert after_ledger["state"] == "finalized"
        assert after_ledger["version"] == before_ledger["version"]
        assert await fetch_outbox(owner_factory, record.task_id) == before_outbox
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_enqueue_scope_filter_leaves_chat_completion_untouched(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    first = await seed_tenant(owner_factory)
    second = await seed_tenant(owner_factory)
    try:
        await seed_ledger_row(
            owner_factory,
            _expired_claim(first, "enqueue-scope", "worker.extraction.enqueue"),
        )
        await seed_ledger_row(
            owner_factory,
            _expired_claim(second, "chat-scope", "chat.completion"),
        )
        await run_reconcile_batch(worker_factory, ReconcileConfig(jitter=0.0))
        assert await fetch_ledger(owner_factory, first.org_id, "enqueue-scope") is None
        chat = await fetch_ledger(owner_factory, second.org_id, "chat-scope")
        assert chat is not None
        assert chat["state"] == "claimed"
    finally:
        await cleanup_tenant(owner_factory, first)
        await cleanup_tenant(owner_factory, second)


@pytest.mark.asyncio
async def test_anomalous_expired_claim_with_outbox_preserves_outbox_row(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    outbox_schema: None,
) -> None:
    del outbox_schema
    tenant = await seed_tenant(owner_factory)
    key = "legacy-expired-enqueue"
    try:
        seed = outbox_seed(tenant, key)
        await insert_outbox_row(owner_factory, seed)
        before_outbox = await fetch_outbox(owner_factory, seed.task_id)
        assert before_outbox is not None
        await seed_ledger_row(
            owner_factory,
            _expired_claim(tenant, key, "worker.extraction.enqueue"),
        )
        await run_reconcile_batch(worker_factory, ReconcileConfig(jitter=0.0))
        assert await fetch_ledger(owner_factory, tenant.org_id, key) is None
        assert await fetch_outbox(owner_factory, seed.task_id) == before_outbox
    finally:
        await cleanup_tenant(owner_factory, tenant)
