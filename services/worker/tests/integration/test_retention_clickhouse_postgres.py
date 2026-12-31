"""Real ClickHouse retention: the usage-fact month partition window.

Split from ``test_retention_postgres.py`` to keep each file inside the CodeScene
file-size threshold. The helpers below are used only by the partition test.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from app.extraction.clickhouse_traces import _http_endpoint
from app.retention import (
    ClickHouseUsageFactsPartitions,
    RetentionPolicy,
    SqlAlchemyRetentionStore,
    run_retention_sweep,
)

pytestmark = pytest.mark.integration

_POLICY = RetentionPolicy(
    scrub_after=timedelta(days=7),
    delete_after=timedelta(days=30),
    ledger_after=timedelta(hours=24),
    terminal_ledger_after=timedelta(days=30),
    keep_months=13,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _store(capability_worker_dsn: str) -> SqlAlchemyRetentionStore:
    """The store as the worker runs it: the ``ibex_worker`` login, no role pin."""
    return SqlAlchemyRetentionStore(capability_worker_dsn)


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
