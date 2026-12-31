"""Shared seeding helpers for ADR-0104 idempotency reconciliation tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _sql(statement: str):
    return text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        statement
    )


@dataclass(frozen=True, slots=True)
class LedgerSeed:
    org_id: UUID
    agent_id: UUID
    key: str
    state: str
    operation_scope: str = "memory.create"
    reconcile_attempts: int = 0
    version: int = 1
    updated_at: datetime | None = None
    lease_expires_at: datetime | None = None
    reconcile_next_attempt_at: datetime | None = None
    status_code: int | None = None
    response_payload: bytes | None = None


async def seed_org_agent(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[UUID, UUID]:
    org_id, agent_id = uuid4(), uuid4()
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.organizations (id, name, slug) "
                "VALUES (:id, :name, :slug)"
            ),
            {
                "id": org_id,
                "name": f"Reconcile {org_id.hex[:8]}",
                "slug": f"reconcile-{org_id.hex[:12]}",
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
                "name": "Reconcile agent",
                "slug": f"reconcile-agent-{agent_id.hex[:12]}",
            },
        )
    return org_id, agent_id


async def seed_ledger_row(
    factory: async_sessionmaker[AsyncSession], seed: LedgerSeed
) -> None:
    updated_at = seed.updated_at or datetime.now(UTC)
    reason = seed.state if seed.state != "claimed" else None
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                """
                INSERT INTO ibex_core.idempotency_ledger
                    (organization_id, agent_id, dedupe_key, request_hash, state,
                     status_code, response_payload, lease_expires_at, version,
                     updated_at, operation_scope, reconcile_attempts,
                     reconcile_reason, reconcile_next_attempt_at,
                     reconcile_lease_expires_at, reconcile_last_error)
                VALUES
                    (:org_id, :agent_id, :key, :hash, :state,
                     :status_code, :response_payload, :lease_expires_at, :version,
                     :updated_at, :operation_scope, :reconcile_attempts,
                     :reconcile_reason, :reconcile_next_attempt_at,
                     NULL, NULL)
                """
            ),
            {
                "org_id": seed.org_id,
                "agent_id": seed.agent_id,
                "key": seed.key,
                "hash": "a" * 64,
                "state": seed.state,
                "status_code": seed.status_code,
                "response_payload": seed.response_payload,
                "lease_expires_at": seed.lease_expires_at,
                "version": seed.version,
                "updated_at": updated_at,
                "operation_scope": seed.operation_scope,
                "reconcile_attempts": seed.reconcile_attempts,
                "reconcile_reason": reason,
                "reconcile_next_attempt_at": seed.reconcile_next_attempt_at,
            },
        )


async def fetch_ledger(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, key: str
) -> dict[str, object] | None:
    async with factory() as session:
        row = (
            await session.execute(
                _sql(
                    """
                    SELECT id, state, operation_scope, version, reconcile_attempts,
                           reconcile_reason, reconcile_next_attempt_at,
                           reconcile_last_error
                    FROM ibex_core.idempotency_ledger
                    WHERE organization_id = :org_id AND dedupe_key = :key
                    """
                ),
                {"org_id": org_id, "key": key},
            )
        ).mappings().first()
    return dict(row) if row is not None else None


async def make_due(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, key: str
) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                "UPDATE ibex_core.idempotency_ledger "
                "SET reconcile_next_attempt_at = NOW() - interval '1 minute' "
                "WHERE organization_id = :org_id AND dedupe_key = :key "
                "AND state = 'reconciling'"
            ),
            {"org_id": org_id, "key": key},
        )


async def delete_org_seed(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, agent_id: UUID
) -> None:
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
            _sql("DELETE FROM ibex_core.organizations WHERE id = :id"),
            {"id": org_id},
        )
