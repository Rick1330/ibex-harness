"""Real-PostgreSQL concurrency tests for ADR-0105 enqueue outbox slice 2."""

from __future__ import annotations

import asyncio
import threading

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.integration.enqueue_outbox_postgres_support import (
    FakePublisher,
    claim_request,
    cleanup_tenant,
    commit_success,
    dispatch_once,
    fetch_ledger,
    fetch_outbox,
    insert_outbox_row,
    make_ledger,
    make_outbox,
    make_payload,
    make_record,
    outbox_rows,
    outbox_schema_present,
    outbox_seed,
    seed_tenant,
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
async def test_concurrent_same_key_claims_produce_one_outbox_row(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "race-key", "a" * 64
    try:
        ledger = make_ledger(worker_factory)
        outbox = make_outbox(worker_factory)
        payload = make_payload(tenant)

        async def attempt():
            outcome = await ledger.claim(
                claim_request(tenant, key, request_hash)
            )
            if outcome.kind != "owned" or outcome.claim is None:
                return outcome, None
            record = make_record(
                tenant, key, payload, request_hash=request_hash
            )
            await commit_success(ledger, outbox, outcome.claim, record)
            return outcome, record

        results = await asyncio.gather(attempt(), attempt())
        owned = [item for item in results if item[0].kind == "owned"]
        assert len(owned) == 1
        other = next(
            item[0] for item in results if item[0].kind != "owned"
        )
        assert other.kind in {"in_progress", "replay", "conflict"}
        if other.kind == "replay":
            assert other.status == 202
        winner = owned[0][1]
        assert winner is not None
        rows = await outbox_rows(owner_factory, tenant.org_id)
        assert len(rows) == 1
        assert rows[0]["task_id"] == winner.task_id
        ledger_row = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert ledger_row is not None
        assert ledger_row["state"] == "finalized"
        assert ledger_row["status_code"] == 202
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_concurrent_dispatchers_do_not_double_ack_same_row(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    seed = outbox_seed(tenant, "concurrent-dispatch-key")
    started = threading.Event()
    release = threading.Event()
    calls: list[tuple[dict, str]] = []
    try:
        await insert_outbox_row(owner_factory, seed)

        def blocking_publisher(kwargs, task_id):
            calls.append((dict(kwargs), task_id))
            started.set()
            release.wait(5)

        first = asyncio.create_task(
            dispatch_once(worker_factory, blocking_publisher)
        )
        try:
            assert await asyncio.to_thread(started.wait, 5)
            second = await dispatch_once(worker_factory, FakePublisher())
            assert second["claimed"] == 0
            assert second["dispatched"] == 0
        finally:
            release.set()
        first_out = await first
        assert first_out["claimed"] == 1
        assert first_out["dispatched"] == 1
        assert len(calls) == 1
        assert calls[0][1] == str(seed.task_id)
        assert await fetch_outbox(owner_factory, seed.task_id) is None
    finally:
        release.set()
        await cleanup_tenant(owner_factory, tenant)
