"""Shared helpers and fakes for ADR-0101 PostgreSQL usage-export tests."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.budget_ledger import BudgetClaimRequest, _AsyncBudgetLedger
from app.db import session_unpinned
from app.extraction.clickhouse_traces import _http_endpoint

_LEASE_SECONDS = 900.0
_PRICES = [
    {
        "provider": "openai",
        "model_pattern": "gpt-4o*",
        "input_cents_per_1k": 10,
        "output_cents_per_1k": 30,
    }
]


def _sql(statement: str):
    return text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        statement
    )

class _FakeCHResponse:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.text = ""


class _FakeCHClient:
    def __init__(self, responses: list[int] | None = None) -> None:
        self.responses = list(responses or [200])
        self.calls: list[dict[str, object]] = []

    def post(self, url: str, **kwargs: object) -> _FakeCHResponse:
        self.calls.append({"url": url, **kwargs})
        status = self.responses.pop(0) if self.responses else 200
        return _FakeCHResponse(status)


async def _seed_org_agent(factory: async_sessionmaker, org_id: UUID, agent_id: UUID) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(
            _sql("INSERT INTO ibex_core.organizations (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": org_id, "name": f"Usage {org_id.hex[:8]}", "slug": f"usage-{org_id.hex[:12]}"},
        )
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.agents (id, org_id, name, slug) "
                "VALUES (:id, :org_id, :name, :slug)"
            ),
            {
                "id": agent_id,
                "org_id": org_id,
                "name": "Usage test agent",
                "slug": f"usage-agent-{agent_id.hex[:12]}",
            },
        )


async def _seed_period_and_card(factory: async_sessionmaker, org_id: UUID) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(
            _sql(
                """
                INSERT INTO ibex_billing.budget_periods
                    (id, org_id, period_start, period_end, cap_cents,
                     spent_cents_cached, enforcement_mode)
                VALUES (:id, :org_id, NOW() - interval '1 day', NOW() + interval '1 day',
                        10000, 0, 'hard_cap')
                """
            ),
            {"id": uuid4(), "org_id": org_id},
        )
        card_id = uuid4()
        await session.execute(
            _sql(
                "INSERT INTO ibex_billing.rate_cards (id, org_id, name, status) "
                "VALUES (:id, :org_id, :name, 'published')"
            ),
            {"id": card_id, "org_id": org_id, "name": f"card-{card_id.hex[:8]}"},
        )
        await session.execute(
            _sql(
                "INSERT INTO ibex_billing.rate_card_versions "
                "(rate_card_id, org_id, version, prices) VALUES (:card_id, :org_id, 1, CAST(:prices AS jsonb))"
            ),
            {"card_id": card_id, "org_id": org_id, "prices": json.dumps(_PRICES)},
        )


async def _seed_full_org(factory: async_sessionmaker) -> tuple[UUID, UUID]:
    org_id, agent_id = uuid4(), uuid4()
    await _seed_org_agent(factory, org_id, agent_id)
    await _seed_period_and_card(factory, org_id)
    return org_id, agent_id


async def _cleanup_org(factory: async_sessionmaker, org_id: UUID, agent_id: UUID) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(
            _sql("DELETE FROM ibex_core.usage_export_outbox WHERE org_id = :org_id"),
            {"org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.budget_reservations WHERE organization_id = :org_id"),
            {"org_id": org_id},
        )
        await session.execute(
            _sql(
                "DELETE FROM ibex_billing.rate_card_versions v USING ibex_billing.rate_cards c "
                "WHERE v.rate_card_id = c.id AND c.org_id = :org_id"
            ),
            {"org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_billing.rate_cards WHERE org_id = :org_id"),
            {"org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_billing.budget_periods WHERE org_id = :org_id"),
            {"org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.agents WHERE id = :id AND org_id = :org_id"),
            {"id": agent_id, "org_id": org_id},
        )
        await session.execute(
            _sql("DELETE FROM ibex_core.organizations WHERE id = :id"),
            {"id": org_id},
        )


async def _claim(
    ledger: _AsyncBudgetLedger,
    org_id: UUID,
    agent_id: UUID,
    tokens: tuple[int, int] = (100, 200),
):
    input_tokens, output_tokens = tokens
    return await ledger.claim(
        BudgetClaimRequest(
            org_id=org_id,
            agent_id=agent_id,
            key="extraction:usage-export-1",
            request_hash="a" * 64,
            provider="openai",
            model="gpt-4o-mini",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
    )


def _ch_query(dsn: str, query: str) -> str:
    url, auth = _http_endpoint(dsn)
    response = httpx.post(url, params={"query": query}, auth=auth, timeout=10.0)
    assert response.status_code < 400, response.text
    return response.text.strip()


async def _insert_late_outbox_row(
    factory: async_sessionmaker, *, org_id: UUID, agent_id: UUID
) -> UUID:
    event_id = uuid4()
    async with session_unpinned(factory) as session:
        await session.execute(
            _sql(
                """
                INSERT INTO ibex_core.usage_export_outbox (
                    event_id, org_id, agent_id, request_id, provider, model,
                    input_tokens, output_tokens, total_tokens, estimated_cost_cents,
                    rate_card_version, completeness, occurred_at, status, attempts,
                    locked_until
                ) VALUES (
                    CAST(:event_id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid),
                    :request_id, 'openai', 'gpt-4o-mini',
                    10, 20, 30, 5, '1', 'complete', NOW(),
                    'pending', 0, NULL
                )
                """
            ),
            {
                "event_id": str(event_id),
                "org_id": str(org_id),
                "agent_id": str(agent_id),
                "request_id": f"late-{event_id}",
            },
        )
    return event_id


async def _outbox_rows(factory: async_sessionmaker, org_id: UUID) -> list[dict]:
    async with session_unpinned(factory) as session:
        result = await session.execute(
            _sql(
                "SELECT event_id, org_id, agent_id, request_id, provider, model, "
                "original_model, fallback_model, fallback_reason, input_tokens, "
                "output_tokens, total_tokens, estimated_cost_cents, rate_card_version, "
                "completeness, occurred_at, status, attempts, locked_until, last_error, "
                "available_at, updated_at "
                "FROM ibex_core.usage_export_outbox WHERE org_id = :org_id"
            ),
            {"org_id": org_id},
        )
        return [dict(row) for row in result.mappings().all()]


async def _age_outbox_row(factory: async_sessionmaker, org_id: UUID, *, available: bool) -> None:
    async with session_unpinned(factory) as session:
        if available:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox "
                    "SET available_at = NOW() - interval '1 minute' WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )
        else:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.usage_export_outbox "
                    "SET updated_at = NOW() - interval '31 days' WHERE org_id = :org_id"
                ),
                {"org_id": org_id},
            )


def _effective_usage_summary(dsn: str, org_id: UUID) -> dict:
    return json.loads(
        _ch_query(
            dsn,
            "SELECT count() AS c, sum(estimated_cost_cents) AS s "
            "FROM ibex.usage_facts_effective "
            f"WHERE org_id = '{org_id}' FORMAT JSONEachRow",
        )
    )


async def _budget_spent(
    factory: async_sessionmaker, org_ids: tuple[UUID, UUID]
) -> dict[str, int]:
    async with session_unpinned(factory) as session:
        result = await session.execute(
            _sql(
                "SELECT org_id, spent_cents_cached FROM ibex_billing.budget_periods "
                "WHERE org_id IN (:org_a, :org_b)"
            ),
            {"org_a": org_ids[0], "org_b": org_ids[1]},
        )
        return {str(row[0]): int(row[1]) for row in result.fetchall()}


async def _lock_waiter_seen(
    factory: async_sessionmaker, pattern: str, *, timeout: float = 5.0
) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        async with session_unpinned(factory) as session:
            result = await session.execute(
                _sql(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE wait_event_type = 'Lock' AND query LIKE :pattern"
                ),
                {"pattern": pattern},
            )
            if int(result.scalar_one()) > 0:
                return True
        await asyncio.sleep(0.05)
    return False
