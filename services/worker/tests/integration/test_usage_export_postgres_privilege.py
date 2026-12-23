"""Least-privilege and finalize-rollback PostgreSQL tests for ADR-0101."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.budget_ledger import (
    BudgetLedgerError,
    BudgetLedgerUnavailableError,
    _AsyncBudgetLedger,
)
from app.db import (
    session_as_app_org,
    session_as_purge_org,
    session_as_usage_export,
    session_unpinned,
)
from app.usage_fact_contract import usage_export_event_id
from tests.integration.usage_export_postgres_support import (
    _LEASE_SECONDS,
    _claim,
    _cleanup_org,
    _outbox_rows,
    _seed_full_org,
    _sql,
)

pytestmark = pytest.mark.integration

_OUTBOX_SELECT = "SELECT count(*) FROM ibex_core.usage_export_outbox"
_OUTBOX_UPDATE = (
    "UPDATE ibex_core.usage_export_outbox SET status = 'failed' WHERE org_id = :org_id"
)
_OUTBOX_DELETE = "DELETE FROM ibex_core.usage_export_outbox WHERE org_id = :org_id"
_OUTBOX_INSERT = (
    "INSERT INTO ibex_core.usage_export_outbox (event_id, org_id, agent_id, "
    "request_id, provider, model, input_tokens, output_tokens, total_tokens, "
    "estimated_cost_cents, rate_card_version, completeness, occurred_at) VALUES "
    "(CAST(:event_id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid), "
    ":request_id, 'openai', 'gpt-4o-mini', 1, 1, 2, 1, '1', 'complete', NOW())"
)


async def _execute_as_app(
    worker_factory: async_sessionmaker,
    org_id: str,
    statement: str,
    statement_params: dict | None = None,
) -> None:
    async with session_as_app_org(worker_factory, org_id) as session:
        await session.execute(_sql(statement), statement_params)


async def _execute_as_usage_export(
    worker_factory: async_sessionmaker,
    statement: str,
    statement_params: dict | None = None,
) -> None:
    async with session_as_usage_export(worker_factory) as session:
        await session.execute(_sql(statement), statement_params)


async def _execute_as_raw_worker(
    worker_factory: async_sessionmaker,
    statement: str,
    statement_params: dict | None = None,
) -> None:
    async with worker_factory() as session:
        await session.execute(_sql(statement), statement_params)

_PERMISSION_DENIED = "permission denied|42501|InsufficientPrivilege"
_RLS_DENIED = "row-level security|42501|InsufficientPrivilege"


async def _assert_app_outbox_denied(
    worker_factory: async_sessionmaker, org_id: str, params: dict
) -> None:
    for statement, statement_params in (
        (_OUTBOX_SELECT, None),
        (_OUTBOX_UPDATE, params),
        (_OUTBOX_DELETE, params),
    ):
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await _execute_as_app(
                worker_factory, org_id, statement, statement_params
            )


async def _insert_app_event(
    worker_factory: async_sessionmaker, org_id: str, agent_id: str
) -> None:
    event_id = uuid4()
    async with session_as_app_org(worker_factory, org_id) as session:
        inserted = await session.execute(
            _sql(_OUTBOX_INSERT),
            {
                "org_id": org_id,
                "agent_id": agent_id,
                "event_id": str(event_id),
                "request_id": f"app-insert-{event_id}",
            },
        )
        assert inserted.rowcount == 1


async def _assert_cross_org_app_insert_denied(
    worker_factory: async_sessionmaker, org_id: str, agent_id: str
) -> None:
    with pytest.raises(Exception, match=_RLS_DENIED):
        async with session_as_app_org(worker_factory, org_id) as session:
            await session.execute(
                _sql(_OUTBOX_INSERT),
                {
                    "org_id": str(uuid4()),
                    "agent_id": agent_id,
                    "event_id": str(uuid4()),
                    "request_id": f"cross-org-{uuid4()}",
                },
            )


async def _assert_usage_export_and_worker_denied(
    worker_factory: async_sessionmaker, params: dict
) -> None:
    for statement, statement_params in (
        (_OUTBOX_SELECT, None),
        (_OUTBOX_UPDATE, params),
        (_OUTBOX_DELETE, params),
        (_OUTBOX_INSERT, {**params, "request_id": "denied-write"}),
    ):
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await _execute_as_usage_export(
                worker_factory, statement, statement_params
            )
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await _execute_as_raw_worker(
                worker_factory, statement, statement_params
            )


async def _assert_purge_scope_and_delete(
    worker_factory: async_sessionmaker, org_id: str, params: dict
) -> None:
    async with session_as_purge_org(worker_factory, org_id) as session:
        visible = await session.execute(
            _sql("SELECT count(org_id) FROM ibex_core.usage_export_outbox")
        )
        assert int(visible.scalar_one()) == 2
    async with session_as_purge_org(worker_factory, org_id) as session:
        with pytest.raises(Exception, match=_PERMISSION_DENIED):
            await session.execute(
                _sql(
                    "SELECT provider FROM ibex_core.usage_export_outbox "
                    "WHERE org_id = :org_id"
                ),
                params,
            )
    async with session_as_purge_org(worker_factory, org_id) as session:
        deleted = await session.execute(_sql(_OUTBOX_DELETE), params)
        assert deleted.rowcount == 2


@pytest.mark.asyncio
async def test_least_privilege_roles_cannot_read_or_update_outbox(
    migrated_postgres: str, owner_factory: async_sessionmaker, worker_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        params = {"org_id": str(org_id), "event_id": str(uuid4()), "agent_id": str(agent_id)}
        # ibex_app may only INSERT its own org's row (the atomic finalize path).
        await _assert_app_outbox_denied(worker_factory, str(org_id), params)
        await _insert_app_event(worker_factory, str(org_id), str(agent_id))
        assert len(await _outbox_rows(owner_factory, org_id)) == 2
        await _assert_cross_org_app_insert_denied(
            worker_factory, str(org_id), str(agent_id)
        )
        assert len(await _outbox_rows(owner_factory, org_id)) == 2
        # ibex_usage_export holds EXECUTE on the definer functions only, and
        # the raw ibex_worker login does not inherit direct outbox access.
        await _assert_usage_export_and_worker_denied(worker_factory, params)
        # ibex_purge can count/delete its org's rows but cannot read payload columns.
        await _assert_purge_scope_and_delete(worker_factory, str(org_id), params)
        assert await _outbox_rows(owner_factory, org_id) == []
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_finalize_rolls_back_reservation_when_outbox_insert_fails(
    migrated_postgres: str, owner_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        event_id = usage_export_event_id(
            org_id=org_id, reservation_id=claim.claim_id, finalized_version=claim.version + 1
        )
        # Pre-seed the deterministic event id so the outbox INSERT fails with
        # a real primary-key violation after the reservation UPDATE.
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "INSERT INTO ibex_core.usage_export_outbox ("
                    "event_id, org_id, agent_id, request_id, provider, model, "
                    "input_tokens, output_tokens, total_tokens, estimated_cost_cents, "
                    "rate_card_version, completeness, occurred_at) VALUES ("
                    "CAST(:event_id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid), "
                    "'conflict-row', 'openai', 'gpt-4o-mini', 1, 1, 2, 1, '1', 'complete', NOW())"
                ),
                {"event_id": str(event_id), "org_id": str(org_id), "agent_id": str(agent_id)},
            )
        with pytest.raises(BudgetLedgerUnavailableError):
            await ledger.finalize(claim, input_tokens=100, output_tokens=200)
        async with session_unpinned(owner_factory) as session:
            row = (
                await session.execute(
                    _sql(
                        "SELECT state, amount_final_cents, version "
                        "FROM ibex_core.budget_reservations "
                        "WHERE organization_id = :org_id"
                    ),
                    {"org_id": org_id},
                )
            ).first()
        assert row is not None
        assert row[0] == "claimed"
        assert row[1] is None
        assert int(row[2]) == claim.version
        assert len(await _outbox_rows(owner_factory, org_id)) == 1
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql("DELETE FROM ibex_core.usage_export_outbox WHERE org_id = :org_id"),
                {"org_id": org_id},
            )
        # The rolled-back claim is retryable and emits the event once.
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        rows = await _outbox_rows(owner_factory, org_id)
        assert len(rows) == 1
        assert rows[0]["event_id"] == event_id
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)


@pytest.mark.asyncio
async def test_finalize_invalid_payload_rolls_back_reservation_and_outbox(
    migrated_postgres: str, owner_factory: async_sessionmaker
) -> None:
    del migrated_postgres
    org_id, agent_id = await _seed_full_org(owner_factory)
    try:
        ledger = _AsyncBudgetLedger(owner_factory, lease_seconds=_LEASE_SECONDS)
        claim = await _claim(ledger, org_id, agent_id)
        assert claim is not None
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.budget_reservations SET provider = ' ' "
                    "WHERE organization_id = :org_id"
                ),
                {"org_id": org_id},
            )
        with pytest.raises(BudgetLedgerError, match="invalid usage export payload"):
            await ledger.finalize(claim, input_tokens=100, output_tokens=200)
        async with session_unpinned(owner_factory) as session:
            row = (
                await session.execute(
                    _sql(
                        "SELECT state, amount_final_cents, version "
                        "FROM ibex_core.budget_reservations "
                        "WHERE organization_id = :org_id"
                    ),
                    {"org_id": org_id},
                )
            ).first()
        assert row is not None
        assert row[0] == "claimed"
        assert row[1] is None
        assert int(row[2]) == claim.version
        assert await _outbox_rows(owner_factory, org_id) == []
        async with session_unpinned(owner_factory) as session:
            await session.execute(
                _sql(
                    "UPDATE ibex_core.budget_reservations SET provider = 'openai' "
                    "WHERE organization_id = :org_id"
                ),
                {"org_id": org_id},
            )
        assert await ledger.finalize(claim, input_tokens=100, output_tokens=200) == "complete"
        assert len(await _outbox_rows(owner_factory, org_id)) == 1
    finally:
        await _cleanup_org(owner_factory, org_id, agent_id)
