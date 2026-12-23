"""Real ClickHouse tests for ADR-0101 exact query-time dedupe projection."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from app.budget_ledger import _AsyncBudgetLedger
from app.config import Settings
from app.db import session_unpinned
from app.extraction.clickhouse_traces import _http_endpoint
from app.tasks.billing_reconcile import (
    HttpClickHouseQuerier,
    NoopBudgetCacheInvalidator,
    SqlAlchemySpendStore,
    run_budget_spent_rollup,
)
from app.tasks.org_deletion_stores import stage_clickhouse
from app.usage_export import deliver_pending_usage_events, insert_usage_fact_event
from app.usage_fact_contract import usage_fact_from_outbox_row
from tests.integration.lifecycle_erasure_harness import CH_DSN, require_clickhouse
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _budget_spent,
    _claim,
    _cleanup_org,
    _effective_usage_summary,
    _outbox_rows,
    _seed_full_org,
    _sql,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def usage_clickhouse_dsn() -> str:
    dsn = os.environ.get("CLICKHOUSE_TEST_HTTP_DSN") or os.environ.get("CLICKHOUSE_DSN") or CH_DSN
    return require_clickhouse(dsn)


@dataclass(frozen=True, slots=True)
class _FactRow:
    org_id: object
    request_id: str
    occurred_at: str
    amounts: tuple[int, int | None]


def _ch(dsn: str, query: str, content: str | None = None) -> str:
    url, auth = _http_endpoint(dsn)
    response = httpx.post(
        url,
        params={"query": query},
        content=content,
        headers={"Content-Type": "application/json"} if content else None,
        auth=auth,
        timeout=10.0,
    )
    assert response.status_code < 400, response.text
    return response.text.strip()


def _ts(day: int) -> str:
    return datetime(2026, 1, day, tzinfo=UTC).strftime("%Y-%m-%d %H:%M:%S.000")


def _insert_rows(dsn: str, query: str, rows: list[dict]) -> None:
    _ch(dsn, query, "\n".join(json.dumps(row) for row in rows) + "\n")


def _org_counts(dsn: str, org_id: object) -> tuple[int, int]:
    legacy = json.loads(
        _ch(
            dsn,
            "SELECT count() AS c FROM ibex.usage_facts "
            f"WHERE org_id = '{org_id}' FORMAT JSONEachRow",
        )
    )
    events = json.loads(
        _ch(
            dsn,
            "SELECT count() AS c FROM ibex.usage_fact_events "
            f"WHERE org_id = '{org_id}' FORMAT JSONEachRow",
        )
    )
    return int(legacy["c"]), int(events["c"])


def _effective_summary(dsn: str, org_id: object) -> dict:
    return json.loads(
        _ch(
            dsn,
            "SELECT count() AS c, sum(estimated_cost_cents) AS s "
            "FROM ibex.usage_facts_effective "
            f"WHERE org_id = '{org_id}' FORMAT JSONEachRow",
        )
    )


def _effective_request_summary(dsn: str, org_id: object, request_id: str) -> dict:
    return json.loads(
        _ch(
            dsn,
            "SELECT count() AS c, sum(estimated_cost_cents) AS s, "
            "sum(ifNull(actual_cost_cents, 0)) AS a "
            "FROM ibex.usage_facts_effective "
            f"WHERE org_id = '{org_id}' AND request_id = '{request_id}' "
            "FORMAT JSONEachRow",
        )
    )


def _legacy_row(fact: _FactRow) -> dict:
    cost, actual = fact.amounts
    return {
        "request_id": fact.request_id,
        "org_id": str(fact.org_id),
        "agent_id": str(uuid4()),
        "provider": "openai",
        "model": "gpt-4o",
        "original_model": None,
        "fallback_model": None,
        "fallback_reason": "",
        "input_tokens": 10,
        "output_tokens": 20,
        "total_tokens": 30,
        "estimated_cost_cents": cost,
        "actual_cost_cents": actual,
        "rate_card_version": "1",
        "completeness": "partial",
        "occurred_at": fact.occurred_at,
    }


def _worker_row(fact: _FactRow, event_id: object) -> dict:
    row = _legacy_row(fact)
    row.update(
        {"event_id": str(event_id), "model": "gpt-4o-mini", "received_at": fact.occurred_at}
    )
    return row


def _seed_dedupe_fixture(dsn: str) -> dict[str, object]:
    org_a, org_b = uuid4(), uuid4()
    duplicate_legacy = f"legacy-dup-{uuid4()}"
    collision = f"collision-{uuid4()}"
    worker_dup_event = uuid4()
    worker_dup_request = str(worker_dup_event)
    legacy_specs = [
        (org_a, duplicate_legacy, "2026-01-15 00:00:00.000", (100, 70)),
        (org_a, duplicate_legacy, "2026-01-16 00:00:00.000", (101, 71)),
        (org_a, collision, "2026-01-17 00:00:00.000", (99, 50)),
        (org_b, f"b-{uuid4()}", "2026-01-17 00:00:00.000", (5, None)),
    ]
    worker_specs = [
        (uuid4(), org_a, collision, "2026-01-17 00:00:00.000", (42, None)),
        (worker_dup_event, org_a, worker_dup_request, "2026-01-18 00:00:00.000", (33, 9)),
        # Cross-partition duplicate for the same stable worker identity.
        (worker_dup_event, org_a, worker_dup_request, "2026-02-18 00:00:00.000", (33, 9)),
    ]
    _insert_rows(
        dsn,
        "INSERT INTO ibex.usage_facts FORMAT JSONEachRow",
        [_legacy_row(_FactRow(*spec)) for spec in legacy_specs],
    )
    _insert_rows(
        dsn,
        "INSERT INTO ibex.usage_fact_events FORMAT JSONEachRow",
        [_worker_row(_FactRow(*spec[1:]), spec[0]) for spec in worker_specs],
    )
    return {
        "org_a": org_a,
        "org_b": org_b,
        "duplicate_legacy": duplicate_legacy,
        "collision": collision,
        "worker_dup_request": worker_dup_request,
    }


def test_usage_facts_effective_preserves_legacy_rows_and_dedupes_worker_events(
    usage_clickhouse_dsn: str,
) -> None:
    ids = _seed_dedupe_fixture(usage_clickhouse_dsn)
    org_a, org_b = ids["org_a"], ids["org_b"]
    summary_a = _effective_summary(usage_clickhouse_dsn, org_a)
    summary_b = _effective_summary(usage_clickhouse_dsn, org_b)
    # Every legacy row counts (100 + 101 + 99), plus worker 42 and one 33 duplicate.
    assert int(summary_a["c"]) == 5
    assert int(summary_a["s"]) == 375
    assert int(summary_b["c"]) == 1
    assert int(summary_b["s"]) == 5

    collision = _effective_request_summary(usage_clickhouse_dsn, org_a, ids["collision"])
    assert int(collision["c"]) == 2
    assert int(collision["s"]) == 141
    duplicate = _effective_request_summary(
        usage_clickhouse_dsn, org_a, ids["duplicate_legacy"]
    )
    assert int(duplicate["c"]) == 2
    assert int(duplicate["s"]) == 201
    assert int(duplicate["a"]) == 141
    worker_dup = _effective_request_summary(
        usage_clickhouse_dsn, org_a, ids["worker_dup_request"]
    )
    assert int(worker_dup["c"]) == 1
    assert int(worker_dup["s"]) == 33
    assert int(worker_dup["a"]) == 9


@pytest.mark.asyncio
async def test_org_deletion_clickhouse_erases_usage_tables_for_one_tenant(
    usage_clickhouse_dsn: str,
) -> None:
    org_a, org_b = uuid4(), uuid4()
    occurred = _ts(10)
    legacy_row = _legacy_row(_FactRow(org_a, f"erase-legacy-{uuid4()}", occurred, (5, None)))
    event_a = _worker_row(_FactRow(org_a, f"erase-a-{uuid4()}", occurred, (7, None)), uuid4())
    event_b = _worker_row(_FactRow(org_b, f"erase-b-{uuid4()}", occurred, (9, None)), uuid4())
    _insert_rows(usage_clickhouse_dsn, "INSERT INTO ibex.usage_facts FORMAT JSONEachRow", [legacy_row])
    _insert_rows(
        usage_clickhouse_dsn,
        "INSERT INTO ibex.usage_fact_events FORMAT JSONEachRow",
        [event_a, event_b],
    )
    assert _org_counts(usage_clickhouse_dsn, org_a) == (1, 1)
    assert _org_counts(usage_clickhouse_dsn, org_b) == (0, 1)

    await stage_clickhouse(
        Settings(clickhouse_dsn=usage_clickhouse_dsn), org_id=str(org_a)
    )

    assert _org_counts(usage_clickhouse_dsn, org_a) == (0, 0)
    assert _org_counts(usage_clickhouse_dsn, org_b) == (0, 1)

@pytest.mark.asyncio
async def test_clickhouse_delivery_reconciles_and_crash_after_insert_dedupes(
    owner_factory,
    worker_factory,
    usage_clickhouse_dsn: str,
    capability_worker_dsn: str,
) -> None:
    clickhouse_http_dsn = usage_clickhouse_dsn
    org_a, agent_a = await _seed_full_org(owner_factory)
    org_b, agent_b = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim_a = await _claim(ledger, org_a, agent_a)
        assert claim_a is not None
        assert await ledger.finalize(claim_a, input_tokens=100, output_tokens=200) == "complete"
        assert await ledger.finalize(claim_a, input_tokens=100, output_tokens=200) == "complete"
        claim_b = await _claim(ledger, org_b, agent_b, (1000, 0))
        assert claim_b is not None
        assert await ledger.finalize(claim_b, input_tokens=1000, output_tokens=0) == "complete"
        assert len(await _outbox_rows(owner_factory, org_a)) == 1

        http_client = httpx.Client()
        try:
            # Simulate a crash after ClickHouse insert but before the outbox
            # ack: the A event is already in ClickHouse while its outbox row is
            # in_flight with an expired lease and must be reclaimed/redelivered.
            row_a = (await _outbox_rows(owner_factory, org_a))[0]
            insert_usage_fact_event(
                dsn=clickhouse_http_dsn,
                event=usage_fact_from_outbox_row(row_a),
                client=http_client,
            )
            async with session_unpinned(owner_factory) as session:
                await session.execute(
                    _sql(
                        "UPDATE ibex_core.usage_export_outbox "
                        "SET status = 'in_flight', attempts = 1, "
                        "locked_until = NOW() - interval '1 minute' "
                        "WHERE org_id = :org_id"
                    ),
                    {"org_id": org_a},
                )
            counts = await deliver_pending_usage_events(
                session_factory=worker_factory,
                clickhouse_dsn=clickhouse_http_dsn,
                client=http_client,
            )
            assert counts["delivered"] == 2
            assert await _outbox_rows(owner_factory, org_a) == []
            assert await _outbox_rows(owner_factory, org_b) == []
            rows_a = _effective_usage_summary(clickhouse_http_dsn, org_a)
            rows_b = _effective_usage_summary(clickhouse_http_dsn, org_b)
            assert int(rows_a["c"]) == 1
            assert int(rows_a["s"]) == 7
            assert int(rows_b["c"]) == 1
            assert int(rows_b["s"]) == 10
            store = SqlAlchemySpendStore(capability_worker_dsn)
            try:
                await run_budget_spent_rollup(
                    querier=HttpClickHouseQuerier(clickhouse_http_dsn),
                    store=store,
                    invalidator=NoopBudgetCacheInvalidator(),
                )
            finally:
                await store.aclose()
            spent = await _budget_spent(owner_factory, (org_a, org_b))
            assert spent[str(org_a)] == 7
            assert spent[str(org_b)] == 10
        finally:
            http_client.close()
    finally:
        await _cleanup_org(owner_factory, org_a, agent_a)
        await _cleanup_org(owner_factory, org_b, agent_b)


def test_usage_facts_effective_read_budget_prunes_org_and_time(
    usage_clickhouse_dsn: str,
) -> None:
    dsn = usage_clickhouse_dsn
    org_a, org_b = uuid4(), uuid4()
    agent = uuid4()
    columns = (
        "event_id, request_id, org_id, agent_id, provider, model, original_model, "
        "fallback_model, fallback_reason, input_tokens, output_tokens, total_tokens, "
        "estimated_cost_cents, actual_cost_cents, rate_card_version, completeness, "
        "occurred_at"
    )

    def _insert_select(org: object, when: str, count_expr: str) -> None:
        _ch(
            dsn,
            f"""
            INSERT INTO ibex.usage_fact_events ({columns})
            SELECT generateUUIDv4(), toString(generateUUIDv4()), toUUID('{org}'),
                   toUUID('{agent}'), 'openai', 'gpt-4o-mini', NULL, NULL, '',
                   10, 20, 30, 5, NULL, '1', 'complete',
                   toDateTime64('{when}', 3, 'UTC')
            FROM {count_expr}
            """,
        )

    try:
        _ch(dsn, "ALTER TABLE ibex.usage_fact_events DROP PARTITION 209901")
        _ch(dsn, "ALTER TABLE ibex.usage_fact_events DROP PARTITION 209903")
        _insert_select(org_b, "2099-01-15 00:00:00.000", "numbers(20000)")
        _insert_select(org_a, "2099-03-15 00:00:00.000", "numbers(20000)")
        _insert_select(org_a, "2099-01-15 00:00:00.000", "numbers(1)")
        result = _ch(
            dsn,
            f"""
            SELECT count() AS requests, sum(estimated_cost_cents) AS s
            FROM ibex.usage_facts_effective
            WHERE org_id = '{org_a}'
              AND occurred_at >= '2099-01-01 00:00:00.000'
              AND occurred_at < '2099-02-01 00:00:00.000'
            SETTINGS max_rows_to_read = 10000
            """,
        )
        requests, cost = result.split("\t")
        assert int(requests) == 1
        assert int(cost) == 5
    finally:
        _ch(dsn, "ALTER TABLE ibex.usage_fact_events DROP PARTITION 209901")
        _ch(dsn, "ALTER TABLE ibex.usage_fact_events DROP PARTITION 209903")
