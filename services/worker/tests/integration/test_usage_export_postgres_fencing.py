"""Retry, fencing, and lock-ordering PostgreSQL tests for ADR-0101."""

from __future__ import annotations

import asyncio
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import budget_ledger as budget_ledger_mod
from app.budget_ledger import (
    BudgetLedgerClaimClosedError,
    BudgetLedgerUnavailableError,
    _AsyncBudgetLedger,
)
from app.config import Settings
from app.db import (
    session_as_purge_org,
    session_as_usage_export,
    session_unpinned,
)
from app.extraction.batch import BatchJob, run_batch_extraction
from app.tasks import org_deletion
from app.tasks.org_deletion import _stage_postgres
from app.usage_export import deliver_pending_usage_events
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _claim,
    _cleanup_org,
    _FakeCHClient,
    _FakeCHResponse,
    _lock_waiter_seen,
    _outbox_rows,
    _seed_full_org,
    _sql,
)
from tests.unit.extraction_fakes import (
    FakeProvider,
    RecordingWriter,
    completed_store,
    sample_turns,
)

pytestmark = pytest.mark.integration


async def _stop_tasks(
    *tasks: asyncio.Task[Any] | None, release: asyncio.Event | None = None
) -> None:
    if release is not None:
        release.set()
    pending = [task for task in tasks if task is not None]
    for task in pending:
        if not task.done():
            task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _finalized_ledger(
    owner_factory: async_sessionmaker, org_id: Any, agent_id: Any
) -> _AsyncBudgetLedger:
    ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
    claim = await _claim(ledger, org_id, agent_id)
    assert claim is not None
    assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
    return ledger


async def _execute_owner(
    factory: async_sessionmaker, statement: str, params: dict[str, Any]
) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(_sql(statement), params)


class _LoopBudgetLedger:
    def __init__(self, core: _AsyncBudgetLedger, loop: Any, calls: dict[str, int]) -> None:
        self.core = core
        self.loop = loop
        self.calls = calls

    def claim(self, request: Any) -> Any:
        self.calls["claim"] += 1
        return asyncio.run_coroutine_threadsafe(
            self.core.claim(request), self.loop
        ).result()

    def finalize(self, claim: Any, *, input_tokens: int, output_tokens: int) -> str:
        self.calls["finalize"] += 1
        if self.calls["finalize"] == 1:
            raise BudgetLedgerUnavailableError("transient finalize failure")
        return asyncio.run_coroutine_threadsafe(
            self.core.finalize(
                claim, input_tokens=input_tokens, output_tokens=output_tokens
            ),
            self.loop,
        ).result()

    def release(self, claim: Any) -> None:
        asyncio.run_coroutine_threadsafe(self.core.release(claim), self.loop).result()


class _BlockingCHClient:
    def __init__(
        self,
        started: threading.Event,
        release: threading.Event,
        completed: threading.Event,
    ) -> None:
        self.started = started
        self.release = release
        self.completed = completed
        self.calls = 0

    def post(self, url: str, **kwargs: Any) -> _FakeCHResponse:
        del url, kwargs
        self.calls += 1
        self.started.set()
        self.release.wait(5)
        self.completed.set()
        return _FakeCHResponse(200)


@dataclass(slots=True)
class _GateState:
    locked: asyncio.Event
    release: asyncio.Event
    paused: dict[str, bool]


@asynccontextmanager
async def _gated_app_scope(real_ctx: Any, gate: _GateState, factory: Any, org: Any):
    async with real_ctx(factory, org) as inner:
        class _PausingSession:
            async def execute(self, statement: Any, params: Any = None) -> Any:
                result = await inner.execute(statement, params)
                if (
                    not gate.paused["done"]
                    and str(statement).strip()
                    == budget_ledger_mod._USAGE_EXPORT_ORG_LOCK_SQL.strip()
                ):
                    gate.paused["done"] = True
                    gate.locked.set()
                    await gate.release.wait()
                return result

            def __getattr__(self, name: str) -> Any:
                return getattr(inner, name)

        yield _PausingSession()


@pytest.mark.asyncio
async def test_delivery_max_attempts_and_validation_poison(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        await _finalized_ledger(owner_factory, org_id, agent_id)
        await _execute_owner(
            owner_factory,
            "UPDATE ibex_core.usage_export_outbox "
            "SET status = 'failed', attempts = 7, available_at = NOW() - interval '1 minute' "
            "WHERE org_id = :org_id",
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
        await _finalized_ledger(owner_factory, org2, agent2)
        await _execute_owner(
            owner_factory,
            "UPDATE ibex_core.usage_export_outbox SET provider = ' ' WHERE org_id = :org_id",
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
        await _finalized_ledger(owner_factory, org_id, agent_id)
        row = (await _outbox_rows(owner_factory, org_id))[0]
        event_id = row["event_id"]
        await _execute_owner(
            owner_factory,
            "UPDATE ibex_core.usage_export_outbox "
            "SET status = 'in_flight', attempts = 1, "
            "locked_until = NOW() + interval '10 minutes' WHERE org_id = :org_id",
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
        wrong_org = uuid4()
        async with session_as_usage_export(worker_factory) as session:
            for sql in (
                "SELECT ibex_core.usage_export_outbox_begin_delivery(:e,:o,1)",
                "SELECT ibex_core.usage_export_outbox_ack_delivered(:e,:o,1)",
                "SELECT ibex_core.usage_export_outbox_mark_failure(:e,:o,1,'failed',1,'x')",
            ):
                result = await session.execute(
                    _sql(sql), {"e": event_id, "o": wrong_org}
                )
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
        await _execute_owner(
            owner_factory,
            "UPDATE ibex_core.usage_export_outbox "
            "SET locked_until = NOW() - interval '1 minute' WHERE org_id = :org_id",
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
    locked = asyncio.Event()
    release = asyncio.Event()
    finalize_task: asyncio.Task[str] | None = None
    purge_task: asyncio.Task[None] | None = None
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        gate = _GateState(locked=locked, release=release, paused={"done": False})
        real_ctx = budget_ledger_mod.session_as_app_org
        monkeypatch.setattr(
            budget_ledger_mod,
            "session_as_app_org",
            lambda factory, org: _gated_app_scope(real_ctx, gate, factory, org),
        )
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
        await _stop_tasks(finalize_task, purge_task, release=release)
        monkeypatch.setattr(
            budget_ledger_mod,
            "session_as_app_org",
            budget_ledger_mod.session_as_app_org,
        )
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_finalize_waits_for_org_deletion_lock_and_leaves_no_orphan(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    purge_locked = asyncio.Event()
    release_purge = asyncio.Event()
    purge_task: asyncio.Task[None] | None = None
    finalize_task: asyncio.Task[str] | None = None
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None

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
        await _stop_tasks(purge_task, finalize_task, release=release_purge)
        await _cleanup_org(owner_factory, org_id, agent_id)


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
    job_id = uuid4()
    async with session_unpinned(owner_factory) as session:
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.org_deletion_jobs (id, org_id, status) "
                "VALUES (CAST(:job AS uuid), CAST(:org AS uuid), 'pending')"
            ),
            {"job": str(job_id), "org": str(org_id)},
        )
    settings = Settings(
        database_url=os.environ["POSTGRES_TEST_DSN"],
        clickhouse_dsn="http://127.0.0.1:1/ibex",
        org_deletion_deployed_stores="postgres,clickhouse",
    )
    monkeypatch.setattr(org_deletion, "get_settings", lambda: settings)
    stage_started = asyncio.Event()
    release_stage = asyncio.Event()
    staged_orgs: list[str] = []

    async def _gated_stage_clickhouse(_settings: Any, *, org_id: str) -> None:
        staged_orgs.append(org_id)
        stage_started.set()
        await release_stage.wait()

    monkeypatch.setattr(
        org_deletion, "_stage_clickhouse", _gated_stage_clickhouse
    )
    saga_task = asyncio.create_task(
        org_deletion._run_delete(job_id=str(job_id), org_id=str(org_id))
    )
    begin_task: asyncio.Task[bool] | None = None
    try:
        await asyncio.wait_for(stage_started.wait(), timeout=5)
        assert await _outbox_rows(owner_factory, org_id) == []

        async def _begin() -> bool:
            async with session_as_usage_export(worker_factory) as session:
                result = await session.execute(
                    _sql(
                        "SELECT ibex_core.usage_export_outbox_begin_delivery("
                        ":event_id, :org_id, 1)"
                    ),
                    {"event_id": uuid4(), "org_id": org_id},
                )
                return bool(result.scalar_one())

        begin_task = asyncio.create_task(_begin())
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
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql("DELETE FROM ibex_core.deletion_store_receipts WHERE job_id = :job"),
                {"job": str(job_id)},
            )
            await session.execute(
                _sql("DELETE FROM ibex_core.org_deletion_jobs WHERE id = :job"),
                {"job": str(job_id)},
            )
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_begin_delivery_waits_for_org_deletion_lock(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    locked = asyncio.Event()
    release = asyncio.Event()
    purge_task: asyncio.Task[None] | None = None
    delivery_task: asyncio.Task[dict[str, int]] | None = None
    try:
        await _finalized_ledger(owner_factory, org_id, agent_id)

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
        await _stop_tasks(purge_task, delivery_task, release=release)
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_outbox_functions_reject_out_of_bounds_arguments(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    event_id = uuid4()
    cases = (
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
    try:
        for sql, params, message in cases:
            async with session_as_usage_export(worker_factory) as session:
                with pytest.raises(Exception, match=message):
                    await session.execute(_sql(sql), params)
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_claim_pending_limit_claims_one_row_without_burning_other_attempts(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_a, agent_a = await _seed_full_org(owner_factory)
    org_b, agent_b = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        for org, agent in ((org_a, agent_a), (org_b, agent_b)):
            claim = await _claim(ledger, org, agent)
            assert claim is not None
            assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        async with session_as_usage_export(worker_factory) as session:
            rows = (
                await session.execute(
                    _sql(
                        "SELECT event_id, attempts "
                        "FROM ibex_core.usage_export_outbox_claim_pending(1, 60.0)"
                    )
                )
            ).mappings().all()
        assert len(rows) == 1
        assert int(rows[0]["attempts"]) == 1
        states = {
            (row["status"], int(row["attempts"]))
            for row in await _outbox_rows(owner_factory, org_a)
            + await _outbox_rows(owner_factory, org_b)
        }
        assert states == {("in_flight", 1), ("pending", 0)}
    finally:
        await _cleanup_org(owner_factory, org_a, agent_a)
        await _cleanup_org(owner_factory, org_b, agent_b)


@pytest.mark.asyncio
async def test_transient_finalize_retries_with_real_claim_lease(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        core = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        calls = {"claim": 0, "finalize": 0}
        provider = FakeProvider()
        writer = RecordingWriter()
        job = BatchJob(
            org_id=org_id,
            agent_id=agent_id,
            session_id=uuid4(),
            turns=sample_turns(1),
            provider=provider,
            memory_writer=writer,
            clickhouse_dsn=None,
            session_store=completed_store(),
            budget_ledger=_LoopBudgetLedger(
                core, asyncio.get_running_loop(), calls
            ),  # type: ignore[arg-type]
        )
        result = await asyncio.to_thread(run_batch_extraction, job)
        assert result.memories_written == 1
        assert len(writer.writes) == 1
        assert provider.calls == 1
        assert calls == {"claim": 1, "finalize": 2}
        rows = await _outbox_rows(owner_factory, org_id)
        assert len(rows) == 1
        assert rows[0]["status"] == "pending"
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_cancelled_delivery_keeps_org_lock_until_insert_finishes(
    migrated_postgres: str,
    owner_factory: async_sessionmaker,
    worker_factory: async_sessionmaker,
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    started = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    client = _BlockingCHClient(started, release, completed)
    purge_locked = asyncio.Event()
    delivery_task: asyncio.Task[dict[str, int]] | None = None
    purge_task: asyncio.Task[None] | None = None
    try:
        await _finalized_ledger(owner_factory, org_id, agent_id)
        delivery_task = asyncio.create_task(
            deliver_pending_usage_events(
                session_factory=worker_factory,
                clickhouse_dsn="clickhouse://localhost:8123/ibex",
                client=client,  # type: ignore[arg-type]
            )
        )
        await asyncio.wait_for(asyncio.to_thread(started.wait, 5), timeout=6)
        delivery_task.cancel()
        await asyncio.sleep(0.05)
        assert not delivery_task.done()

        async def purge() -> None:
            async with session_as_purge_org(worker_factory, str(org_id)) as session:
                await session.execute(
                    _sql("SELECT pg_advisory_xact_lock(hashtext(CAST(:org_id AS text)))"),
                    {"org_id": str(org_id)},
                )
                purge_locked.set()
                await _stage_postgres(session, org_id=str(org_id))

        purge_task = asyncio.create_task(purge())
        assert await _lock_waiter_seen(owner_factory, "%pg_advisory_xact_lock%"), (
            "cancelled delivery must keep the org lock until the insert finishes"
        )
        assert not purge_locked.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(delivery_task, timeout=5)
        assert completed.is_set()
        await asyncio.wait_for(purge_task, timeout=5)
        assert purge_locked.is_set()
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        release.set()
        await _stop_tasks(delivery_task, purge_task)
        await _cleanup_org(owner_factory, org_id, agent_id)
