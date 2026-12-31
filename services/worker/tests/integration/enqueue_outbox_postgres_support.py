"""Shared fixtures/helpers for ADR-0105 enqueue outbox integration tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import (
    app_org_scope,
    app_probe_scope,
    session_as_enqueue_dispatch,
    session_unpinned,
)
from app.enqueue_dispatch import DispatchConfig, deliver_pending_worker_enqueues
from app.enqueue_outbox import (
    EnqueueRecord,
    PostgresEnqueueOutbox,
    encode_outbox_payload,
)
from app.idempotency_ledger import (
    ClaimPrincipal,
    ClaimRequest,
    ClaimToken,
    PostgresIdempotencyLedger,
)

TURN_TEXT = "private-turn-content"
_DEFAULT_HASH = "a" * 64

_ORG_DELETE_SQL = (
    "UPDATE ibex_core.organizations SET deleted_at = NOW(), status = 'cancelled' "
    "WHERE id = :org_id"
)
_ORG_CANCEL_SQL = (
    "UPDATE ibex_core.organizations SET status = 'cancelled' WHERE id = :org_id"
)
_MAKE_DUE_SQL = (
    "UPDATE ibex_core.worker_enqueue_outbox "
    "SET available_at = NOW() - interval '1 minute' WHERE task_id = :task_id"
)
_EXPIRE_LEASE_SQL = (
    "UPDATE ibex_core.worker_enqueue_outbox "
    "SET locked_until = NOW() - interval '1 minute' WHERE task_id = :task_id"
)
_AGE_UPDATED_SQL = (
    "UPDATE ibex_core.worker_enqueue_outbox "
    "SET updated_at = NOW() - CAST(:days AS integer) * INTERVAL '1 day' "
    "WHERE task_id = :task_id"
)
_FORCE_POISON_SQL = (
    "UPDATE ibex_core.worker_enqueue_outbox "
    "SET status = 'poison', attempts = 8, locked_until = NULL, "
    "last_error = :error WHERE task_id = :task_id"
)
_BEGIN_DELIVERY_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_begin_delivery("
    ":task_id, :org_id, :attempts)"
)
_REQUEUE_POISON_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_requeue(:task_id, :org_id)"
)
_PRUNE_POISON_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_prune_poison(:before)"
)


def sql(statement: str):
    return text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        statement
    )


async def _execute_unpinned(
    factory: async_sessionmaker[AsyncSession], statement: str, params: dict[str, Any]
) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(sql(statement), params)


async def _dispatch_scalar(
    factory: async_sessionmaker[AsyncSession], statement: str, params: dict[str, Any]
) -> Any:
    async with session_as_enqueue_dispatch(factory) as session:
        result = await session.execute(sql(statement), params)
        return result.scalar_one()


@dataclass(frozen=True, slots=True)
class Tenant:
    org_id: UUID
    agent_id: UUID
    session_id: UUID


@dataclass(frozen=True, slots=True)
class OutboxSeed:
    task_id: UUID
    org_id: UUID
    agent_id: UUID
    session_id: UUID
    dedupe_key: str
    payload: dict[str, Any]
    request_hash: str = _DEFAULT_HASH
    status: str = "pending"
    attempts: int = 0
    locked_until: datetime | None = None
    last_error: str | None = None


class FakePublisher:
    """Capture publish calls and optionally raise a fresh error per call."""

    def __init__(
        self, error_factory: Callable[[], BaseException] | None = None
    ) -> None:
        self.error_factory = error_factory
        self.calls: list[tuple[dict[str, Any], str]] = []

    def __call__(self, kwargs: dict[str, Any], task_id: str) -> None:
        self.calls.append((dict(kwargs), task_id))
        if self.error_factory is not None:
            raise self.error_factory()


async def seed_tenant(factory: async_sessionmaker[AsyncSession]) -> Tenant:
    org_id, agent_id = uuid4(), uuid4()
    async with session_unpinned(factory) as session:
        await session.execute(
            sql(
                "INSERT INTO ibex_core.organizations (id, name, slug) "
                "VALUES (:id, :name, :slug)"
            ),
            {
                "id": org_id,
                "name": f"Outbox {org_id.hex[:8]}",
                "slug": f"outbox-{org_id.hex[:12]}",
            },
        )
        await session.execute(
            sql(
                "INSERT INTO ibex_core.agents (id, org_id, name, slug) "
                "VALUES (:id, :org_id, :name, :slug)"
            ),
            {
                "id": agent_id,
                "org_id": org_id,
                "name": "Outbox test agent",
                "slug": f"outbox-agent-{agent_id.hex[:12]}",
            },
        )
    return Tenant(org_id=org_id, agent_id=agent_id, session_id=uuid4())


async def cleanup_tenant(
    factory: async_sessionmaker[AsyncSession], tenant: Tenant
) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(
            sql("DELETE FROM ibex_core.worker_enqueue_outbox WHERE org_id = :org_id"),
            {"org_id": tenant.org_id},
        )
        await session.execute(
            sql("DELETE FROM ibex_core.idempotency_ledger WHERE organization_id = :org_id"),
            {"org_id": tenant.org_id},
        )
        await session.execute(
            sql("DELETE FROM ibex_core.legal_holds WHERE org_id = :org_id"),
            {"org_id": tenant.org_id},
        )
        await session.execute(
            sql("DELETE FROM ibex_core.agents WHERE id = :id AND org_id = :org_id"),
            {"id": tenant.agent_id, "org_id": tenant.org_id},
        )
        await session.execute(
            sql("DELETE FROM ibex_core.organizations WHERE id = :id"),
            {"id": tenant.org_id},
        )


async def mark_org_deleted(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    await _execute_unpinned(factory, _ORG_DELETE_SQL, {"org_id": org_id})


async def mark_org_cancelled(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    await _execute_unpinned(factory, _ORG_CANCEL_SQL, {"org_id": org_id})


def make_payload(tenant: Tenant, content: str = TURN_TEXT) -> dict[str, Any]:
    return {
        "org_id": str(tenant.org_id),
        "agent_id": str(tenant.agent_id),
        "session_id": str(tenant.session_id),
        "turns": [{"turn_index": 0, "role": "user", "content": content}],
    }


def make_record(
    tenant: Tenant,
    key: str,
    payload: dict[str, Any],
    **overrides: Any,
) -> EnqueueRecord:
    return EnqueueRecord(
        task_id=overrides.get("task_id") or uuid4(),
        org_id=tenant.org_id,
        agent_id=tenant.agent_id,
        session_id=tenant.session_id,
        dedupe_key=key,
        request_hash=overrides.get("request_hash", _DEFAULT_HASH),
        payload=payload,
    )


def claim_request(
    tenant: Tenant, key: str, request_hash: str = _DEFAULT_HASH
) -> ClaimRequest:
    return ClaimRequest(
        principal=ClaimPrincipal(org_id=tenant.org_id, agent_id=tenant.agent_id),
        key=key,
        request_hash=request_hash,
        operation="worker.extraction.enqueue",
    )


def make_ledger(
    factory: async_sessionmaker[AsyncSession],
) -> PostgresIdempotencyLedger:
    return PostgresIdempotencyLedger(
        factory,
        lease_seconds=30,
        session_scope=app_org_scope(factory),
        probe_scope=app_probe_scope(factory),
    )


def make_outbox(
    factory: async_sessionmaker[AsyncSession],
) -> PostgresEnqueueOutbox:
    return PostgresEnqueueOutbox(
        factory,
        session_scope=app_org_scope(factory),
        app_probe_scope=app_probe_scope(factory),
    )


async def claim_owned(
    ledger: PostgresIdempotencyLedger,
    tenant: Tenant,
    key: str,
    request_hash: str = _DEFAULT_HASH,
) -> ClaimToken:
    outcome = await ledger.claim(claim_request(tenant, key, request_hash))
    assert outcome.kind == "owned", outcome.kind
    assert outcome.claim is not None
    return outcome.claim


async def commit_success(
    ledger: PostgresIdempotencyLedger,
    outbox: PostgresEnqueueOutbox,
    claim: ClaimToken,
    record: EnqueueRecord,
) -> bytes:
    return await outbox.commit_atomic(
        ledger,
        claim,
        record,
        payload_json=encode_outbox_payload(record.payload),
    )


async def commit_tenant_request(
    factory: async_sessionmaker[AsyncSession],
    tenant: Tenant,
    key: str,
    request_hash: str = _DEFAULT_HASH,
):
    ledger = make_ledger(factory)
    outbox = make_outbox(factory)
    payload = make_payload(tenant)
    claim = await claim_owned(ledger, tenant, key, request_hash)
    record = make_record(tenant, key, payload, request_hash=request_hash)
    body = await commit_success(ledger, outbox, claim, record)
    return ledger, outbox, record, body


async def outbox_schema_present(
    factory: async_sessionmaker[AsyncSession],
) -> bool:
    async with factory() as session:
        return bool(
            await session.scalar(
                sql(
                    "SELECT to_regclass('ibex_core.worker_enqueue_outbox') IS NOT NULL "
                    "AND to_regprocedure("
                    "'ibex_core.worker_enqueue_outbox_lookup(uuid,uuid,text)'"
                    ") IS NOT NULL"
                )
            )
        )


def outbox_seed(
    tenant: Tenant, key: str, **overrides: Any
) -> OutboxSeed:
    values: dict[str, Any] = {
        "task_id": uuid4(),
        "org_id": tenant.org_id,
        "agent_id": tenant.agent_id,
        "session_id": tenant.session_id,
        "dedupe_key": key,
        "payload": make_payload(tenant),
    }
    values.update(overrides)
    return OutboxSeed(**values)


async def insert_outbox_row(
    factory: async_sessionmaker[AsyncSession], seed: OutboxSeed
) -> None:
    payload = json.dumps(seed.payload, ensure_ascii=False, separators=(",", ":"))
    params = {
        "task_id": seed.task_id,
        "org_id": seed.org_id,
        "agent_id": seed.agent_id,
        "session_id": seed.session_id,
        "dedupe_key": seed.dedupe_key,
        "request_hash": seed.request_hash,
        "payload": payload,
        "status": seed.status,
        "attempts": seed.attempts,
        "locked_until": seed.locked_until,
        "last_error": seed.last_error,
    }
    async with session_unpinned(factory) as session:
        await session.execute(
            sql(
                """
                INSERT INTO ibex_core.worker_enqueue_outbox
                  (task_id, org_id, agent_id, session_id, dedupe_key,
                   request_hash, payload, status, attempts, locked_until,
                   last_error)
                VALUES
                  (CAST(:task_id AS uuid), CAST(:org_id AS uuid),
                   CAST(:agent_id AS uuid), CAST(:session_id AS uuid),
                   :dedupe_key, :request_hash, CAST(:payload AS jsonb),
                   :status, :attempts, CAST(:locked_until AS timestamptz),
                   :last_error)
                """
            ),
            params,
        )


def decode_payload(raw: object) -> Any:
    return json.loads(raw) if isinstance(raw, str) else dict(raw)  # type: ignore[arg-type]


async def fetch_outbox(
    factory: async_sessionmaker[AsyncSession], task_id: UUID
) -> dict[str, Any] | None:
    async with session_unpinned(factory) as session:
        row = (
            await session.execute(
                sql(
                    "SELECT task_id, org_id, agent_id, session_id, dedupe_key, "
                    "request_hash, payload::text AS payload, status, attempts, "
                    "available_at, locked_until, last_error, created_at, updated_at "
                    "FROM ibex_core.worker_enqueue_outbox "
                    "WHERE task_id = :task_id"
                ),
                {"task_id": task_id},
            )
        ).mappings().first()
    return dict(row) if row is not None else None


async def outbox_rows(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> list[dict[str, Any]]:
    async with session_unpinned(factory) as session:
        rows = (
            await session.execute(
                sql(
                    "SELECT task_id, org_id, agent_id, session_id, dedupe_key, "
                    "request_hash, payload::text AS payload, status, attempts, "
                    "available_at, locked_until, last_error, created_at, updated_at "
                    "FROM ibex_core.worker_enqueue_outbox "
                    "WHERE org_id = :org_id ORDER BY created_at, task_id"
                ),
                {"org_id": org_id},
            )
        ).mappings().all()
    return [dict(row) for row in rows]


async def fetch_ledger(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, key: str
) -> dict[str, Any] | None:
    async with session_unpinned(factory) as session:
        row = (
            await session.execute(
                sql(
                    "SELECT organization_id, agent_id, dedupe_key, request_hash, "
                    "state, status_code, response_payload, version, lease_expires_at "
                    "FROM ibex_core.idempotency_ledger "
                    "WHERE organization_id = :org_id AND dedupe_key = :key"
                ),
                {"org_id": org_id, "key": key},
            )
        ).mappings().first()
    return dict(row) if row is not None else None


async def delete_ledger_row(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, key: str
) -> None:
    async with session_unpinned(factory) as session:
        await session.execute(
            sql(
                "DELETE FROM ibex_core.idempotency_ledger "
                "WHERE organization_id = :org_id AND dedupe_key = :key"
            ),
            {"org_id": org_id, "key": key},
        )


async def claim_pending(
    factory: async_sessionmaker[AsyncSession], limit: int = 1
) -> list[dict[str, Any]]:
    params = {"limit": limit, "lease_seconds": 60.0}
    async with session_as_enqueue_dispatch(factory) as session:
        result = await session.execute(
            sql(
                "SELECT task_id, org_id, agent_id, session_id, payload, attempts "
                "FROM ibex_core.worker_enqueue_outbox_claim_pending("
                ":limit, :lease_seconds)"
            ),
            params,
        )
        return [dict(row) for row in result.mappings().all()]


async def begin_delivery(
    factory: async_sessionmaker[AsyncSession],
    task_id: UUID,
    org_id: UUID,
    attempts: int = 1,
) -> bool:
    params = {"task_id": task_id, "org_id": org_id, "attempts": attempts}
    return bool(await _dispatch_scalar(factory, _BEGIN_DELIVERY_SQL, params))


async def prune_poison_at(
    factory: async_sessionmaker[AsyncSession], before: datetime
) -> int:
    value = await _dispatch_scalar(factory, _PRUNE_POISON_SQL, {"before": before})
    return int(value or 0)


async def requeue_poison(
    factory: async_sessionmaker[AsyncSession], task_id: UUID, org_id: UUID
) -> bool:
    params = {"task_id": task_id, "org_id": org_id}
    return bool(await _dispatch_scalar(factory, _REQUEUE_POISON_SQL, params))


async def make_due(
    factory: async_sessionmaker[AsyncSession], task_id: UUID
) -> None:
    await _execute_unpinned(factory, _MAKE_DUE_SQL, {"task_id": task_id})


async def expire_lease(
    factory: async_sessionmaker[AsyncSession], task_id: UUID
) -> None:
    await _execute_unpinned(factory, _EXPIRE_LEASE_SQL, {"task_id": task_id})


async def age_updated_at(
    factory: async_sessionmaker[AsyncSession],
    task_id: UUID,
    days: int = 31,
) -> None:
    await _execute_unpinned(
        factory, _AGE_UPDATED_SQL, {"days": days, "task_id": task_id}
    )


async def force_poison(
    factory: async_sessionmaker[AsyncSession],
    task_id: UUID,
    error: str = "publish_failed:RuntimeError",
) -> None:
    await _execute_unpinned(
        factory, _FORCE_POISON_SQL, {"error": error, "task_id": task_id}
    )


async def dispatch_once(
    factory: async_sessionmaker[AsyncSession],
    publisher: Callable[[dict[str, Any], str], None],
) -> dict[str, int]:
    return await deliver_pending_worker_enqueues(
        factory,
        config=DispatchConfig(publisher=publisher, rng=lambda: 0.0),
    )
