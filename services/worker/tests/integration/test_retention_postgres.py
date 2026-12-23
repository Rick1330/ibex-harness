"""Real PostgreSQL + ClickHouse retention windows (P1-21 / P2-12 / P2-15).

The unit tests prove the cutoffs and the report. These prove the three things
only a real store can: the definer functions delete and scrub what the window
says as the ``ibex_worker`` login (which holds no grant on either table), a live
idempotency claim survives a sweep that removes a finalized one, and a whole
ClickHouse partition disappears while the current month's stays.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db import create_engine, create_session_factory
from app.extraction.clickhouse_traces import _http_endpoint
from app.retention import (
    ClickHouseUsageFactsPartitions,
    NoopUsageFactsPartitions,
    RetentionPolicy,
    SqlAlchemyRetentionStore,
    run_retention_sweep,
)
from tests.integration.retention_legal_hold_support import (
    clear_legal_hold,
    delete_legal_hold,
    seed_legal_hold,
)

pytestmark = pytest.mark.integration

_POLICY = RetentionPolicy(
    scrub_after=timedelta(days=7),
    delete_after=timedelta(days=30),
    ledger_after=timedelta(hours=24),
    keep_months=13,
)
_SCRUBBED = "[scrubbed]"


def _sql(statement: str):
    return text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        statement
    )


def _now() -> datetime:
    return datetime.now(UTC)


async def _seed_dead_letter(
    factory: async_sessionmaker,
    *,
    task_id: str,
    failed_at: datetime,
    org_id: UUID | None = None,
) -> str:
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                """
                INSERT INTO ibex_core.failed_tasks
                    (task_name, task_id, args, kwargs, exception_type,
                     exception_message, traceback, retry_count, failed_at, org_id)
                VALUES
                    ('ibex.worker.test.retention', :task_id,
                     '["secret-arg"]'::jsonb, '{"token": "secret"}'::jsonb,
                     'RuntimeError', 'boom: secret payload', 'traceback: secret', 1,
                     :failed_at, :org_id)
                """
            ),
            {"task_id": task_id, "failed_at": failed_at, "org_id": org_id},
        )
    return task_id


async def _delete_dead_letter(factory: async_sessionmaker, task_id: str) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            _sql("DELETE FROM ibex_core.failed_tasks WHERE task_id = :task_id"),
            {"task_id": task_id},
        )


async def _dead_letter(factory: async_sessionmaker, task_id: str) -> dict[str, object] | None:
    async with factory() as session:
        row = (
            (
                await session.execute(
                    _sql(
                        "SELECT args, kwargs, exception_message, traceback "
                        "FROM ibex_core.failed_tasks WHERE task_id = :task_id"
                    ),
                    {"task_id": task_id},
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row is not None else None


async def _seed_org_agent(factory: async_sessionmaker) -> tuple[UUID, UUID]:
    org_id, agent_id = uuid4(), uuid4()
    async with factory() as session, session.begin():
        await session.execute(
            _sql("INSERT INTO ibex_core.organizations (id, name, slug) VALUES (:id, :name, :slug)"),
            {
                "id": org_id,
                "name": f"Retention {org_id.hex[:8]}",
                "slug": f"retention-{org_id.hex[:12]}",
            },
        )
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.agents (id, org_id, name, slug) "
                "VALUES (:id, :org_id, :name, :slug)"
            ),
            {
                "id": agent_id,
                "org_id": org_id,
                "name": "Retention agent",
                "slug": f"retention-agent-{agent_id.hex[:12]}",
            },
        )
    return org_id, agent_id


@dataclass(frozen=True, slots=True)
class _LedgerSeed:
    org_id: UUID
    agent_id: UUID
    key: str
    state: str
    updated_at: datetime


async def _seed_ledger(factory: async_sessionmaker, seed: _LedgerSeed) -> None:
    finalized = seed.state == "finalized"
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                """
                INSERT INTO ibex_core.idempotency_ledger
                    (organization_id, agent_id, dedupe_key, request_hash, state,
                     status_code, response_payload, lease_expires_at, updated_at)
                VALUES
                    (:org_id, :agent_id, :key, :hash, :state,
                     :status_code, :payload, :lease, :updated_at)
                """
            ),
            {
                "org_id": seed.org_id,
                "agent_id": seed.agent_id,
                "key": seed.key,
                "hash": "c" * 64,
                "state": seed.state,
                "status_code": 202 if finalized else None,
                "payload": b'{"ok":true}' if finalized else None,
                "lease": None if finalized else _now() + timedelta(minutes=5),
                "updated_at": seed.updated_at,
            },
        )


async def _ledger_states(factory: async_sessionmaker, org_id: UUID) -> dict[str, str]:
    async with factory() as session:
        rows = (
            await session.execute(
                _sql(
                    "SELECT dedupe_key, state FROM ibex_core.idempotency_ledger "
                    "WHERE organization_id = :org_id"
                ),
                {"org_id": org_id},
            )
        ).fetchall()
    return {str(row.dedupe_key): str(row.state) for row in rows}


async def _delete_seed(factory: async_sessionmaker, org_id: UUID, agent_id: UUID) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            _sql("DELETE FROM ibex_core.idempotency_ledger WHERE organization_id = :org_id"),
            {"org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.agents WHERE id = :id AND org_id = :org_id"),
            {"id": agent_id, "org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.organizations WHERE id = :id"), {"id": org_id}
        )


def _store(capability_worker_dsn: str) -> SqlAlchemyRetentionStore:
    """The store as the worker runs it: the ``ibex_worker`` login, no role pin."""
    return SqlAlchemyRetentionStore(capability_worker_dsn)


async def test_failed_tasks_are_scrubbed_then_deleted_by_window(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
    truncate_failed_tasks: None,
) -> None:
    now = _now()
    expired = await _seed_dead_letter(
        owner_factory, task_id="ret-31d", failed_at=now - timedelta(days=31)
    )
    scrubbable = await _seed_dead_letter(
        owner_factory, task_id="ret-8d", failed_at=now - timedelta(days=8)
    )
    fresh = await _seed_dead_letter(
        owner_factory, task_id="ret-1d", failed_at=now - timedelta(days=1)
    )
    store = _store(capability_worker_dsn)
    try:
        first = await run_retention_sweep(
            store=store, partitions=NoopUsageFactsPartitions(), policy=_POLICY
        )
        second = await run_retention_sweep(
            store=store, partitions=NoopUsageFactsPartitions(), policy=_POLICY
        )
    finally:
        await store.aclose()

    assert first.scrubbed == 2  # the 8-day and 31-day rows
    assert first.deleted_tasks == 1  # only the 31-day row
    # Reads go through the owner: ibex_worker holds no SELECT on the table, only
    # EXECUTE on the retention functions.
    assert await _dead_letter(owner_factory, expired) is None

    kept = await _dead_letter(owner_factory, scrubbable)
    assert kept is not None
    assert kept["args"] == []
    assert kept["kwargs"] == {}
    assert kept["exception_message"] == _SCRUBBED
    assert kept["traceback"] == _SCRUBBED

    untouched = await _dead_letter(owner_factory, fresh)
    assert untouched is not None
    assert untouched["exception_message"] == "boom: secret payload"
    assert "secret-arg" in json.dumps(untouched["args"])

    # Second run: nothing left to scrub or delete.
    assert (second.scrubbed, second.deleted_tasks, second.deleted_ledger) == (0, 0, 0)

    # The fixture truncates only before the test; leaving rows behind makes the
    # next non-truncating test see them once they age past a window.
    await _delete_dead_letter(owner_factory, scrubbable)
    await _delete_dead_letter(owner_factory, fresh)


async def test_a_live_idempotency_claim_survives_the_sweep(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    now = _now()
    org_id, agent_id = await _seed_org_agent(owner_factory)
    for key, state, age in (
        ("finalized-old", "finalized", timedelta(hours=25)),
        ("claimed-old", "claimed", timedelta(hours=25)),
        ("finalized-fresh", "finalized", timedelta(hours=1)),
    ):
        await _seed_ledger(
            owner_factory,
            _LedgerSeed(
                org_id=org_id,
                agent_id=agent_id,
                key=key,
                state=state,
                updated_at=now - age,
            ),
        )
    store = _store(capability_worker_dsn)
    try:
        report = await run_retention_sweep(
            store=store, partitions=NoopUsageFactsPartitions(), policy=_POLICY
        )
        states = await _ledger_states(owner_factory, org_id)
    finally:
        await store.aclose()
        await _delete_seed(owner_factory, org_id, agent_id)

    # The ledger is shared with other suites, so the count is a lower bound; the
    # per-row assertions below are what this test actually pins.
    assert report.deleted_ledger >= 1
    # The live claim is still there even though it is older than the window: it
    # is in-flight work, and removing it would let a retry run twice.
    assert states == {"claimed-old": "claimed", "finalized-fresh": "finalized"}


def _insert_usage_row(
    dsn: str, *, table: str, request_id: str, occurred_at: datetime
) -> None:
    url, auth = _http_endpoint(dsn)
    row = {
        "request_id": request_id,
        "org_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "provider": "openai",
        "model": "gpt-test",
        "input_tokens": 1,
        "output_tokens": 1,
        "total_tokens": 2,
        "estimated_cost_cents": 1,
        "rate_card_version": "v1",
        "occurred_at": occurred_at.strftime("%Y-%m-%d %H:%M:%S.000"),
    }
    if table == "usage_fact_events":
        row["event_id"] = str(uuid4())
    resp = httpx.post(
        url,
        params={"query": f"INSERT INTO ibex.{table} FORMAT JSONEachRow"},
        content=json.dumps(row),
        auth=auth,
        timeout=10.0,
    )
    assert resp.status_code < 400, resp.text


def _insert_usage_fact(dsn: str, *, request_id: str, occurred_at: datetime) -> None:
    _insert_usage_row(
        dsn, table="usage_facts", request_id=request_id, occurred_at=occurred_at
    )


def _insert_usage_fact_event(dsn: str, *, request_id: str, occurred_at: datetime) -> None:
    _insert_usage_row(
        dsn, table="usage_fact_events", request_id=request_id, occurred_at=occurred_at
    )


def _partition_months(dsn: str) -> list[str]:
    source = ClickHouseUsageFactsPartitions(dsn)
    return source.list_months()


def _table_has_month_partition(dsn: str, table: str, month: str) -> bool:
    url, auth = _http_endpoint(dsn)
    query = (
        "SELECT count() FROM system.parts WHERE database = 'ibex' "
        "AND table = {table:String} AND active AND partition_id = {month:String}"
    )
    resp = httpx.post(
        url,
        params={"query": query, "param_table": table, "param_month": month},
        auth=auth,
        timeout=10.0,
    )
    assert resp.status_code < 400, resp.text
    return int(resp.text.strip() or "0") > 0


def test_an_expired_usage_facts_partition_is_dropped_and_the_current_month_kept(
    capability_worker_dsn: str,
    clickhouse_http_dsn: str,
) -> None:
    now = _now()
    old_month = now - timedelta(days=420)  # comfortably past a 13-month window
    events_only_month = old_month - timedelta(days=40)
    # Each run uses fresh ids; the rows carry a unique org and no assertion
    # aggregates over them, so they are left in place rather than scheduling a
    # ClickHouse mutation on a shared table.
    _insert_usage_fact(clickhouse_http_dsn, request_id=f"ret-old-{uuid4()}", occurred_at=old_month)
    _insert_usage_fact(clickhouse_http_dsn, request_id=f"ret-new-{uuid4()}", occurred_at=now)
    _insert_usage_fact_event(
        clickhouse_http_dsn, request_id=f"ret-event-old-{uuid4()}", occurred_at=old_month
    )
    _insert_usage_fact_event(
        clickhouse_http_dsn, request_id=f"ret-event-new-{uuid4()}", occurred_at=now
    )
    _insert_usage_fact_event(
        clickhouse_http_dsn,
        request_id=f"ret-event-only-{uuid4()}",
        occurred_at=events_only_month,
    )

    before = _partition_months(clickhouse_http_dsn)
    old_partition = old_month.strftime("%Y%m")
    events_only_partition = events_only_month.strftime("%Y%m")
    assert old_partition in before
    assert events_only_partition in before
    assert _table_has_month_partition(clickhouse_http_dsn, "usage_facts", old_partition)
    assert _table_has_month_partition(clickhouse_http_dsn, "usage_fact_events", old_partition)
    assert _table_has_month_partition(
        clickhouse_http_dsn, "usage_fact_events", events_only_partition
    )
    assert not _table_has_month_partition(
        clickhouse_http_dsn, "usage_facts", events_only_partition
    )

    async def _sweep_twice():
        # One loop and one engine: the pool binds connections to the loop that
        # created them, so a second asyncio.run would reuse a dead connection.
        store = _store(capability_worker_dsn)
        try:
            first = await run_retention_sweep(
                store=store,
                partitions=ClickHouseUsageFactsPartitions(clickhouse_http_dsn),
                policy=_POLICY,
            )
            second = await run_retention_sweep(
                store=store,
                partitions=ClickHouseUsageFactsPartitions(clickhouse_http_dsn),
                policy=_POLICY,
            )
        finally:
            await store.aclose()
        return first, second

    first, second = asyncio.run(_sweep_twice())

    assert old_partition in first.dropped_months
    assert events_only_partition in first.dropped_months
    assert old_partition not in _partition_months(clickhouse_http_dsn)
    assert events_only_partition not in _partition_months(clickhouse_http_dsn)
    current_partition = now.strftime("%Y%m")
    for table in ("usage_facts", "usage_fact_events"):
        assert not _table_has_month_partition(clickhouse_http_dsn, table, old_partition)
        assert _table_has_month_partition(clickhouse_http_dsn, table, current_partition)
    assert not _table_has_month_partition(
        clickhouse_http_dsn, "usage_fact_events", events_only_partition
    )
    # The dropped partitions are gone from the listing, so a second sweep has
    # nothing left to drop rather than failing on a missing partition.
    assert old_partition not in second.dropped_months
    assert events_only_partition not in second.dropped_months


async def test_worker_cannot_reach_either_table_without_the_definer(
    capability_worker_dsn: str,
) -> None:
    """The sweep's cross-tenant reach is the function owner's, not a grant.

    Without the three functions the worker login has nothing to run these
    windows with: ``failed_tasks`` is INSERT-only for ``ibex_app`` and
    ``idempotency_ledger`` grants no DELETE to ``ibex_worker``. Granting it
    either would let a task reach every tenant's rows directly.
    """
    engine = create_engine(Settings(database_url=capability_worker_dsn))
    statements = (
        "SELECT 1 FROM ibex_core.failed_tasks LIMIT 1",
        "DELETE FROM ibex_core.idempotency_ledger WHERE false",
    )
    try:
        for statement in statements:
            with pytest.raises(DBAPIError) as caught:
                async with engine.begin() as conn:
                    await conn.execute(_sql(statement))
            assert "permission denied" in str(caught.value).lower(), statement
    finally:
        await engine.dispose()


_RETENTION_CALLS = (
    (
        "ibex_core.retention_scrub_failed_tasks(timestamptz)",
        "SELECT ibex_core.retention_scrub_failed_tasks(TIMESTAMPTZ 'epoch')",
    ),
    (
        "ibex_core.retention_delete_failed_tasks(timestamptz)",
        "SELECT ibex_core.retention_delete_failed_tasks(TIMESTAMPTZ 'epoch')",
    ),
    (
        "ibex_core.retention_delete_finalized_idempotency(timestamptz)",
        "SELECT ibex_core.retention_delete_finalized_idempotency(TIMESTAMPTZ 'epoch')",
    ),
)


async def test_a_tenant_identity_cannot_execute_the_retention_functions(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    """The cross-tenant reach is the function owner's, never a tenant grant.

    Migration 000076 records the three bodies as cross-tenant by design. That
    reach is only acceptable while it is unreachable from a tenant identity:
    ``ibex_app`` holds no EXECUTE (so PUBLIC holds none either, because
    ``has_function_privilege`` counts inherited and PUBLIC grants), and a
    worker session that switches into the tenant role is refused at call time.
    """
    async with owner_factory() as session:
        for function, _call in _RETENTION_CALLS:
            for role, expected in (("ibex_worker", True), ("ibex_app", False)):
                granted = (
                    await session.execute(
                        _sql("SELECT has_function_privilege(:role, :function, 'EXECUTE')"),
                        {"role": role, "function": function},
                    )
                ).scalar_one()
                assert granted is expected, (role, function)

    engine = create_engine(Settings(database_url=capability_worker_dsn))
    try:
        for function, call in _RETENTION_CALLS:
            with pytest.raises(DBAPIError) as caught:
                async with engine.begin() as conn:
                    await conn.execute(_sql("SET LOCAL ROLE ibex_app"))
                    # A 1970 cutoff matches no row, so a mistakenly granted call
                    # still would not change data.
                    await conn.execute(_sql(call))
            assert "permission denied" in str(caught.value).lower(), function
    finally:
        await engine.dispose()


async def test_the_functions_refuse_a_cutoff_in_the_future(
    capability_worker_dsn: str,
) -> None:
    """A future cutoff would purge rows the window has not reached."""
    store = _store(capability_worker_dsn)
    try:
        for window in (
            store.scrub_failed_tasks,
            store.delete_failed_tasks,
            store.delete_finalized_ledger,
        ):
            with pytest.raises(DBAPIError) as caught:
                await window(_now() + timedelta(days=1))
            assert "must be <= NOW()" in str(caught.value)
    finally:
        await store.aclose()


async def _sweep(store: SqlAlchemyRetentionStore) -> None:
    await run_retention_sweep(store=store, partitions=NoopUsageFactsPartitions(), policy=_POLICY)


async def test_a_held_org_keeps_its_finalized_idempotency_row_until_release(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    """A hold preserves the replay record; clearing it hands the row back to the window.

    The live claim is seeded alongside on purpose: a hold changes nothing about
    the ``finalized`` safety rule, so a ``claimed`` row survives both sweeps.
    """
    now = _now()
    org_id, agent_id = await _seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    store = _store(capability_worker_dsn)
    try:
        hold_id = await seed_legal_hold(owner_factory, org_id)
        for key, state in (("held-finalized", "finalized"), ("held-claimed", "claimed")):
            await _seed_ledger(
                owner_factory,
                _LedgerSeed(
                    org_id=org_id,
                    agent_id=agent_id,
                    key=key,
                    state=state,
                    updated_at=now - timedelta(hours=25),
                ),
            )

        await _sweep(store)
        assert await _ledger_states(owner_factory, org_id) == {
            "held-finalized": "finalized",
            "held-claimed": "claimed",
        }

        await clear_legal_hold(owner_factory, hold_id)
        await _sweep(store)
        # The hold no longer protects the expired replay record; the live claim
        # is in-flight work and is never eligible.
        assert await _ledger_states(owner_factory, org_id) == {"held-claimed": "claimed"}
    finally:
        await store.aclose()
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await _delete_seed(owner_factory, org_id, agent_id)


async def test_a_hold_for_one_org_does_not_protect_another_orgs_expired_row(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    now = _now()
    held_org, held_agent = await _seed_org_agent(owner_factory)
    swept_org, swept_agent = await _seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    store = _store(capability_worker_dsn)
    try:
        hold_id = await seed_legal_hold(owner_factory, held_org)
        for org_id, agent_id, key in (
            (held_org, held_agent, "held"),
            (swept_org, swept_agent, "swept"),
        ):
            await _seed_ledger(
                owner_factory,
                _LedgerSeed(
                    org_id=org_id,
                    agent_id=agent_id,
                    key=key,
                    state="finalized",
                    updated_at=now - timedelta(hours=25),
                ),
            )

        await _sweep(store)

        assert await _ledger_states(owner_factory, held_org) == {"held": "finalized"}
        assert await _ledger_states(owner_factory, swept_org) == {}
    finally:
        await store.aclose()
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await _delete_seed(owner_factory, held_org, held_agent)
        await _delete_seed(owner_factory, swept_org, swept_agent)


async def test_a_held_dead_letter_is_neither_scrubbed_nor_deleted_until_release(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    now = _now()
    org_id, agent_id = await _seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    scrub_id = f"ret-hold-scrub-{uuid4()}"
    delete_id = f"ret-hold-delete-{uuid4()}"
    store = _store(capability_worker_dsn)
    try:
        hold_id = await seed_legal_hold(owner_factory, org_id)
        await _seed_dead_letter(
            owner_factory, task_id=scrub_id, failed_at=now - timedelta(days=8), org_id=org_id
        )
        await _seed_dead_letter(
            owner_factory, task_id=delete_id, failed_at=now - timedelta(days=31), org_id=org_id
        )

        await _sweep(store)
        kept = await _dead_letter(owner_factory, scrub_id)
        assert kept is not None
        assert kept["exception_message"] == "boom: secret payload"
        assert "secret-arg" in json.dumps(kept["args"])
        assert await _dead_letter(owner_factory, delete_id) is not None

        await clear_legal_hold(owner_factory, hold_id)
        await _sweep(store)
        scrubbed = await _dead_letter(owner_factory, scrub_id)
        assert scrubbed is not None
        assert scrubbed["exception_message"] == _SCRUBBED
        assert scrubbed["args"] == []
        assert await _dead_letter(owner_factory, delete_id) is None
    finally:
        await store.aclose()
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await _delete_dead_letter(owner_factory, scrub_id)
        await _delete_dead_letter(owner_factory, delete_id)
        await _delete_seed(owner_factory, org_id, agent_id)


async def test_a_dead_letter_without_an_org_stays_on_the_ordinary_window(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    """No tenant can hold a NULL-org row, so nothing protects it."""
    now = _now()
    scrub_id = f"ret-null-scrub-{uuid4()}"
    delete_id = f"ret-null-delete-{uuid4()}"
    store = _store(capability_worker_dsn)
    try:
        await _seed_dead_letter(owner_factory, task_id=scrub_id, failed_at=now - timedelta(days=8))
        await _seed_dead_letter(
            owner_factory, task_id=delete_id, failed_at=now - timedelta(days=31)
        )

        await _sweep(store)

        scrubbed = await _dead_letter(owner_factory, scrub_id)
        assert scrubbed is not None
        assert scrubbed["exception_message"] == _SCRUBBED
        assert await _dead_letter(owner_factory, delete_id) is None
    finally:
        await store.aclose()
        await _delete_dead_letter(owner_factory, scrub_id)
        await _delete_dead_letter(owner_factory, delete_id)


async def test_the_sweep_waits_for_an_exclusive_hold_lock(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    """A sweep cannot pass a hold creation that is committing.

    The sweep functions take the shared advisory key; the hold setter takes it
    exclusively. An exclusive holder here must block the sweep (statement
    timeout) rather than let it run with a snapshot that misses the hold.
    """
    engine = create_engine(Settings(database_url=capability_worker_dsn))
    factory = create_session_factory(engine)
    try:
        async with owner_factory() as holder, holder.begin():
            await holder.execute(
                _sql("SELECT pg_advisory_xact_lock(hashtext('ibex_core.retention_sweep'))")
            )
            async with factory() as session, session.begin():
                await session.execute(_sql("SET LOCAL statement_timeout = '250ms'"))
                with pytest.raises(DBAPIError) as caught:
                    await session.execute(
                        _sql("SELECT ibex_core.retention_scrub_failed_tasks(NOW())")
                    )
    finally:
        await engine.dispose()

    assert "statement timeout" in str(caught.value).lower()


async def test_a_live_claim_is_never_deleted_even_when_its_org_is_held(
    owner_factory: async_sessionmaker,
    capability_worker_dsn: str,
) -> None:
    """The hold predicate is added beside the safety rule, never instead of it."""
    now = _now()
    org_id, agent_id = await _seed_org_agent(owner_factory)
    hold_id: UUID | None = None
    store = _store(capability_worker_dsn)
    try:
        hold_id = await seed_legal_hold(owner_factory, org_id)
        await _seed_ledger(
            owner_factory,
            _LedgerSeed(
                org_id=org_id,
                agent_id=agent_id,
                key="claimed-old",
                state="claimed",
                updated_at=now - timedelta(hours=25),
            ),
        )

        await _sweep(store)

        assert await _ledger_states(owner_factory, org_id) == {"claimed-old": "claimed"}
    finally:
        await store.aclose()
        if hold_id is not None:
            await delete_legal_hold(owner_factory, hold_id)
        await _delete_seed(owner_factory, org_id, agent_id)
