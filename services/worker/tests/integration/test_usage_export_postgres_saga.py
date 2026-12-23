"""Real PostgreSQL tests for the org-deletion saga fence and outbox argument bounds."""

from __future__ import annotations

import asyncio
import os
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.budget_ledger import _AsyncBudgetLedger
from app.config import Settings
from app.db import session_as_usage_export, session_unpinned
from app.tasks import org_deletion
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _claim,
    _cleanup_org,
    _lock_waiter_seen,
    _outbox_rows,
    _seed_full_org,
    _sql,
)

pytestmark = pytest.mark.integration


async def _finalized_ledger(
    owner_factory: async_sessionmaker, org_id: Any, agent_id: Any
) -> None:
    ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
    claim = await _claim(ledger, org_id, agent_id)
    assert claim is not None
    assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"


async def _stop_tasks(*tasks: asyncio.Task[Any] | None) -> None:
    pending = [task for task in tasks if task is not None]
    for task in pending:
        if not task.done():
            task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _seed_deletion_job(owner_factory: async_sessionmaker, org_id: Any) -> Any:
    job_id = uuid4()
    async with session_unpinned(owner_factory) as session:
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.org_deletion_jobs (id, org_id, status) "
                "VALUES (CAST(:job AS uuid), CAST(:org AS uuid), 'pending')"
            ),
            {"job": str(job_id), "org": str(org_id)},
        )
    return job_id


def _deletion_settings() -> Settings:
    return Settings(
        database_url=os.environ["POSTGRES_TEST_DSN"],
        clickhouse_dsn="http://127.0.0.1:1/ibex",
        org_deletion_deployed_stores="postgres,clickhouse",
    )


async def _begin_delivery_session(
    worker_factory: async_sessionmaker, org_id: Any
) -> bool:
    async with session_as_usage_export(worker_factory) as session:
        result = await session.execute(
            _sql(
                "SELECT ibex_core.usage_export_outbox_begin_delivery("
                ":event_id, :org_id, 1)"
            ),
            {"event_id": uuid4(), "org_id": org_id},
        )
        return bool(result.scalar_one())


async def _cleanup_deletion_job(owner_factory: async_sessionmaker, job_id: Any) -> None:
    async with session_unpinned(owner_factory) as session:
        await session.execute(
            _sql("DELETE FROM ibex_core.deletion_store_receipts WHERE job_id = :job"),
            {"job": str(job_id)},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.org_deletion_jobs WHERE id = :job"),
            {"job": str(job_id)},
        )


@pytest.mark.asyncio
async def test_org_deletion_saga_holds_org_lock_through_store_stage(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    await _finalized_ledger(owner_factory, org_id, agent_id)
    job_id = await _seed_deletion_job(owner_factory, org_id)
    monkeypatch.setattr(org_deletion, "get_settings", _deletion_settings)
    stage_started = asyncio.Event()
    release_stage = asyncio.Event()
    staged_orgs: list[str] = []

    async def _gated_stage_clickhouse(_settings: Any, *, org_id: str) -> None:
        staged_orgs.append(org_id)
        stage_started.set()
        await release_stage.wait()

    monkeypatch.setattr(org_deletion, "_stage_clickhouse", _gated_stage_clickhouse)
    saga_task = asyncio.create_task(
        org_deletion._run_delete(job_id=str(job_id), org_id=str(org_id))
    )
    begin_task: asyncio.Task[bool] | None = None
    try:
        await asyncio.wait_for(stage_started.wait(), timeout=5)
        assert await _outbox_rows(owner_factory, org_id) == []
        begin_task = asyncio.create_task(
            _begin_delivery_session(worker_factory, org_id)
        )
        assert await _lock_waiter_seen(
            owner_factory, "%usage_export_outbox_begin_delivery%"
        ), "deletion must hold the org lock through the store stage"
        assert not begin_task.done()
        release_stage.set()
        out = await asyncio.wait_for(saga_task, timeout=5)
        assert out["status"] == "succeeded", out
        assert staged_orgs == [str(org_id)]
        assert await asyncio.wait_for(begin_task, timeout=5) is False
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        release_stage.set()
        await _stop_tasks(saga_task, begin_task)
        await _cleanup_deletion_job(owner_factory, job_id)
        await _cleanup_org(owner_factory, org_id, agent_id)


def _out_of_bounds_cases(
    org_id: Any, event_id: Any
) -> tuple[tuple[str, dict[str, Any], str], ...]:
    return (
        (
            "SELECT * FROM ibex_core.usage_export_outbox_claim_pending(0, 60.0)",
            {},
            "p_limit must be between 1 and 256",
        ),
        (
            "SELECT * FROM ibex_core.usage_export_outbox_claim_pending(257, 60.0)",
            {},
            "p_limit must be between 1 and 256",
        ),
        (
            "SELECT * FROM ibex_core.usage_export_outbox_claim_pending(1, 0.0)",
            {},
            "p_lease_seconds must be in",
        ),
        (
            "SELECT * FROM ibex_core.usage_export_outbox_claim_pending(1, 3601.0)",
            {},
            "p_lease_seconds must be in",
        ),
        (
            "SELECT ibex_core.usage_export_outbox_begin_delivery(NULL, :o, 1)",
            {"o": org_id},
            "invalid parameters",
        ),
        (
            "SELECT ibex_core.usage_export_outbox_ack_delivered(:e, :o, 0)",
            {"e": event_id, "o": org_id},
            "invalid parameters",
        ),
        (
            (
                "SELECT ibex_core.usage_export_outbox_mark_failure("
                ":e, :o, 1, 'invalid', 1.0, 'x')"
            ),
            {"e": event_id, "o": org_id},
            "p_status must be failed or poison",
        ),
        (
            (
                "SELECT ibex_core.usage_export_outbox_mark_failure("
                ":e, :o, 1, 'failed', -1.0, 'x')"
            ),
            {"e": event_id, "o": org_id},
            "p_delay_seconds must be in",
        ),
        (
            (
                "SELECT ibex_core.usage_export_outbox_mark_failure("
                ":e, :o, 1, 'failed', 3601.0, 'x')"
            ),
            {"e": event_id, "o": org_id},
            "p_delay_seconds must be in",
        ),
        (
            (
                "SELECT ibex_core.usage_export_outbox_prune_poison("
                "NOW() + interval '1 minute')"
            ),
            {},
            "p_before must not be in the future",
        ),
    )


@pytest.mark.asyncio
async def test_outbox_functions_reject_out_of_bounds_arguments(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        for sql, params, message in _out_of_bounds_cases(org_id, uuid4()):
            async with session_as_usage_export(worker_factory) as session:
                with pytest.raises(Exception, match=message):
                    await session.execute(_sql(sql), params)
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)
