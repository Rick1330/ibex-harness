"""Real-PostgreSQL request-path tests for ADR-0105 enqueue outbox slice 2."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_app_org
from app.enqueue_outbox import (
    EnqueueKeyConflict,
    EnqueueOutboxError,
    enqueue_response_body,
)
from app.enqueue_request import _Claim, _lookup_replay, _ValidatedEnqueue
from app.idempotency_ledger import LedgerConflictError
from tests.integration.enqueue_outbox_postgres_support import (
    FakePublisher,
    Tenant,
    begin_delivery,
    claim_owned,
    claim_pending,
    claim_request,
    cleanup_tenant,
    commit_success,
    decode_payload,
    delete_ledger_row,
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
    sql,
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


def _event(
    tenant: Tenant,
    key: str,
    request_hash: str,
    outbox: Any,
) -> _ValidatedEnqueue:
    claim = _Claim(
        org_id=str(tenant.org_id),
        agent_id=str(tenant.agent_id),
        session_id=str(tenant.session_id),
        jti="test-jti",
        expires_at=0,
    )
    return _ValidatedEnqueue(
        kwargs=make_payload(tenant),
        idempotency_key=key,
        ledger=None,
        outbox=outbox,
        claim=claim,
        request_hash=request_hash,
    )


async def _commit_initial(
    worker_factory: async_sessionmaker[AsyncSession],
    tenant: Tenant,
    key: str,
    request_hash: str = "a" * 64,
):
    ledger = make_ledger(worker_factory)
    outbox = make_outbox(worker_factory)
    payload = make_payload(tenant)
    claim = await claim_owned(ledger, tenant, key, request_hash)
    record = make_record(tenant, key, payload, request_hash=request_hash)
    body = await commit_success(ledger, outbox, claim, record)
    return ledger, outbox, payload, record, body


@pytest.mark.asyncio
async def test_atomic_success_commits_outbox_and_finalizes_ledger(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "atomic-success", "a" * 64
    try:
        ledger, outbox, payload, record, body = await _commit_initial(
            worker_factory, tenant, key, request_hash
        )
        assert outbox is not None
        assert body == enqueue_response_body(record.task_id)
        assert body == ('{"task_id":"' + str(record.task_id) + '"}').encode()

        row = await fetch_outbox(owner_factory, record.task_id)
        assert row is not None
        assert row["task_id"] == record.task_id
        assert row["org_id"] == tenant.org_id
        assert row["agent_id"] == tenant.agent_id
        assert row["session_id"] == tenant.session_id
        assert row["dedupe_key"] == key
        assert row["request_hash"] == request_hash
        assert decode_payload(row["payload"]) == payload
        assert row["status"] == "pending"
        assert row["attempts"] == 0

        ledger_row = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert ledger_row is not None
        assert ledger_row["state"] == "finalized"
        assert ledger_row["status_code"] == 202
        assert bytes(ledger_row["response_payload"]) == body

        publisher = FakePublisher()
        out = await dispatch_once(worker_factory, publisher)
        assert out["claimed"] == 1
        assert out["dispatched"] == 1
        assert len(publisher.calls) == 1
        called_kwargs, called_task_id = publisher.calls[0]
        assert called_task_id == str(record.task_id)
        assert called_kwargs == payload
        assert await fetch_outbox(owner_factory, record.task_id) is None

        replay = await ledger.claim(claim_request(tenant, key, request_hash))
        assert replay.kind == "replay"
        assert replay.status == 202
        assert replay.response == body
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_replay_identity_survives_ledger_sweep_and_releases_on_ack(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "swept-ledger-key", "a" * 64
    try:
        ledger, outbox, payload, record, body = await _commit_initial(
            worker_factory, tenant, key, request_hash
        )
        del payload
        await delete_ledger_row(owner_factory, tenant.org_id, key)
        assert await fetch_ledger(owner_factory, tenant.org_id, key) is None

        replay = await outbox.lookup(tenant.org_id, tenant.agent_id, key)
        assert replay is not None
        assert replay.task_id == record.task_id
        assert replay.status == "pending"
        assert replay.request_hash == request_hash
        assert enqueue_response_body(replay.task_id) == body

        response = await _lookup_replay(_event(tenant, key, request_hash, outbox))
        assert response is not None
        assert response.status_code == 202
        assert response.body == body
        conflict = await _lookup_replay(_event(tenant, key, "b" * 64, outbox))
        assert conflict is not None
        assert conflict.status_code == 409

        publisher = FakePublisher()
        out = await dispatch_once(worker_factory, publisher)
        assert out["dispatched"] == 1
        assert len(publisher.calls) == 1
        assert await fetch_outbox(owner_factory, record.task_id) is None

        fresh_claim = await claim_owned(ledger, tenant, key, request_hash)
        fresh = make_record(
            tenant, key, make_payload(tenant),
            request_hash=request_hash, task_id=uuid4(),
        )
        fresh_body = await commit_success(ledger, outbox, fresh_claim, fresh)
        assert fresh.task_id != record.task_id
        assert fresh_body == enqueue_response_body(fresh.task_id)
        fresh_row = await fetch_outbox(owner_factory, fresh.task_id)
        assert fresh_row is not None
        assert fresh_row["task_id"] == fresh.task_id
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_commit_atomic_rolls_back_on_stale_claim_version(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "stale-claim-key", "a" * 64
    try:
        ledger = make_ledger(worker_factory)
        outbox = make_outbox(worker_factory)
        payload = make_payload(tenant)
        claim = await claim_owned(ledger, tenant, key, request_hash)
        record = make_record(tenant, key, payload, request_hash=request_hash)
        stale = replace(claim, version=claim.version + 1)
        with pytest.raises(LedgerConflictError):
            await commit_success(ledger, outbox, stale, record)
        assert await fetch_outbox(owner_factory, record.task_id) is None
        ledger_row = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert ledger_row is not None
        assert ledger_row["state"] == "claimed"
        assert ledger_row["status_code"] is None
        assert ledger_row["response_payload"] is None

        await ledger.release(claim)
        retry_claim = await claim_owned(ledger, tenant, key, request_hash)
        retry_body = await commit_success(ledger, outbox, retry_claim, record)
        assert retry_body == enqueue_response_body(record.task_id)
        assert await fetch_outbox(owner_factory, record.task_id) is not None
        finalized = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert finalized is not None
        assert finalized["state"] == "finalized"
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_commit_atomic_unique_conflict_keeps_existing_row_and_claim(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    key, request_hash = "duplicate-key", "a" * 64
    try:
        existing = outbox_seed(
            tenant, key, payload=make_payload(tenant, "existing turn")
        )
        await insert_outbox_row(owner_factory, existing)
        before = await fetch_outbox(owner_factory, existing.task_id)
        ledger = make_ledger(worker_factory)
        outbox = make_outbox(worker_factory)
        claim = await claim_owned(ledger, tenant, key, request_hash)
        record = make_record(
            tenant, key, make_payload(tenant), request_hash=request_hash
        )
        with pytest.raises(EnqueueKeyConflict):
            await commit_success(ledger, outbox, claim, record)

        after = await fetch_outbox(owner_factory, existing.task_id)
        assert after == before
        assert await fetch_outbox(owner_factory, record.task_id) is None
        ledger_row = await fetch_ledger(owner_factory, tenant.org_id, key)
        assert ledger_row is not None
        assert ledger_row["state"] == "claimed"
        assert ledger_row["response_payload"] is None
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_commit_atomic_duplicate_task_id_is_not_key_conflict(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await seed_tenant(owner_factory)
    shared_task_id = uuid4()
    try:
        existing = outbox_seed(tenant, "existing-key", task_id=shared_task_id)
        await insert_outbox_row(owner_factory, existing)
        before = await fetch_outbox(owner_factory, shared_task_id)
        ledger = make_ledger(worker_factory)
        outbox = make_outbox(worker_factory)
        claim = await claim_owned(ledger, tenant, "new-key", "a" * 64)
        record = make_record(
            tenant,
            "new-key",
            make_payload(tenant),
            request_hash="a" * 64,
            task_id=shared_task_id,
        )
        with pytest.raises(EnqueueOutboxError) as excinfo:
            await commit_success(ledger, outbox, claim, record)
        assert not isinstance(excinfo.value, EnqueueKeyConflict)
        assert await fetch_outbox(owner_factory, shared_task_id) == before
        ledger_row = await fetch_ledger(owner_factory, tenant.org_id, "new-key")
        assert ledger_row is not None
        assert ledger_row["state"] == "claimed"
    finally:
        await cleanup_tenant(owner_factory, tenant)


@pytest.mark.asyncio
async def test_cross_tenant_lookup_isolation_and_guc_mismatch(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_a = await seed_tenant(owner_factory)
    tenant_b = await seed_tenant(owner_factory)
    key, request_hash = "shared-key", "a" * 64
    try:
        ledger = make_ledger(worker_factory)
        outbox = make_outbox(worker_factory)
        for tenant in (tenant_a, tenant_b):
            claim = await claim_owned(ledger, tenant, key, request_hash)
            record = make_record(
                tenant, key, make_payload(tenant), request_hash=request_hash
            )
            await commit_success(ledger, outbox, claim, record)
        rows_a = await outbox_rows(owner_factory, tenant_a.org_id)
        rows_b = await outbox_rows(owner_factory, tenant_b.org_id)
        assert len(rows_a) == 1 and len(rows_b) == 1
        assert rows_a[0]["task_id"] != rows_b[0]["task_id"]

        lookup_b = await outbox.lookup(tenant_b.org_id, tenant_b.agent_id, key)
        assert lookup_b is not None
        assert lookup_b.task_id == rows_b[0]["task_id"]
        assert await outbox.lookup(
            tenant_b.org_id, tenant_a.agent_id, key
        ) is None
        assert await outbox.lookup(
            tenant_a.org_id, tenant_b.agent_id, key
        ) is None

        with pytest.raises(ProgrammingError) as denied:
            async with session_as_app_org(
                worker_factory, str(tenant_b.org_id)
            ) as session:
                await session.execute(
                    sql(
                        "SELECT * FROM ibex_core.worker_enqueue_outbox_lookup("
                        ":p_org_id, :p_agent_id, :p_dedupe_key)"
                    ),
                    {
                        "p_org_id": tenant_a.org_id,
                        "p_agent_id": tenant_a.agent_id,
                        "p_dedupe_key": key,
                    },
                )
        assert getattr(denied.value.orig, "sqlstate", None) == "42501"
    finally:
        await cleanup_tenant(owner_factory, tenant_a)
        await cleanup_tenant(owner_factory, tenant_b)


@pytest.mark.asyncio
async def test_dispatcher_begin_delivery_cannot_fence_other_tenant_row(
    owner_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_a = await seed_tenant(owner_factory)
    tenant_b = await seed_tenant(owner_factory)
    try:
        seed = outbox_seed(tenant_a, "tenant-a-key")
        await insert_outbox_row(owner_factory, seed)
        claimed = await claim_pending(worker_factory, limit=1)
        assert len(claimed) == 1
        assert claimed[0]["task_id"] == seed.task_id
        assert claimed[0]["attempts"] == 1

        assert await begin_delivery(
            worker_factory, seed.task_id, tenant_b.org_id, attempts=1
        ) is False
        row = await fetch_outbox(owner_factory, seed.task_id)
        assert row is not None
        assert row["status"] == "in_flight"
        assert row["attempts"] == 1
        assert await begin_delivery(
            worker_factory, seed.task_id, tenant_a.org_id, attempts=1
        ) is True
    finally:
        await cleanup_tenant(owner_factory, tenant_a)
        await cleanup_tenant(owner_factory, tenant_b)
