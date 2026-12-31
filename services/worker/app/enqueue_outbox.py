"""Durable worker-enqueue outbox adapter (ADR-0105).

The enqueue request path inserts one outbox row and finalizes the idempotency
ledger in the same org-scoped transaction. ``ibex_app`` holds ``INSERT`` only on
``ibex_core.worker_enqueue_outbox``: plain ``INSERT`` is permitted, while a
``RETURNING`` clause or an explicit ``ON CONFLICT (cols)`` target would require
``SELECT`` on the referenced columns and fail with ``42501``. A duplicate key
therefore surfaces as SQLSTATE ``23505`` on the plain insert and maps to
:class:`EnqueueKeyConflict` so the caller rolls back without finalizing.

Replay lookup goes through the bounded SECURITY DEFINER
``worker_enqueue_outbox_lookup`` function, which is the request path's only read
of the table (D1 in migration ``000102``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from ibex_idempotency import FinalizeSpec
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_app, session_as_app_org

MAX_OUTBOX_PAYLOAD_BYTES = 1_048_576
ENQUEUE_RESPONSE_STATUS = 202

_UNIQUE_VIOLATION = "23505"
_DEDUPE_CONSTRAINT = "worker_enqueue_outbox_org_agent_dedupe_key"

# Static SQL with bind parameters only; ``ibex_app`` cannot use RETURNING or an
# explicit ON CONFLICT target without SELECT on the referenced columns.
_INSERT_OUTBOX_SQL = text(
    """
    INSERT INTO ibex_core.worker_enqueue_outbox
      (task_id, org_id, agent_id, session_id, dedupe_key, request_hash, payload)
    VALUES
      (CAST(:task_id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid),
       CAST(:session_id AS uuid), :dedupe_key, :request_hash,
       CAST(:payload AS jsonb))
    """
)  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text

_LOOKUP_OUTBOX_SQL = text(
    """
    SELECT task_id, status, request_hash
    FROM ibex_core.worker_enqueue_outbox_lookup(:p_org_id, :p_agent_id, :p_dedupe_key)
    """
)  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text

_PING_SQL = text(
    """
    SELECT to_regprocedure(
               'ibex_core.worker_enqueue_outbox_lookup(uuid,uuid,text)'
           ) IS NOT NULL AS lookup_exists,
           has_table_privilege(
               current_user, 'ibex_core.worker_enqueue_outbox', 'INSERT'
           ) AS can_insert,
           CASE
               WHEN to_regprocedure(
                   'ibex_core.worker_enqueue_outbox_lookup(uuid,uuid,text)'
               ) IS NOT NULL
               THEN has_function_privilege(
                   current_user,
                   'ibex_core.worker_enqueue_outbox_lookup(uuid,uuid,text)',
                   'EXECUTE'
               )
               ELSE FALSE
           END AS can_execute
    """
)  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text


class EnqueueOutboxError(RuntimeError):
    """Raised when the enqueue outbox cannot admit, look up, or probe a row."""


class EnqueueKeyConflict(EnqueueOutboxError):
    """Raised when ``(org_id, agent_id, dedupe_key)`` already has an outbox row."""


class OutboxPayloadTooLarge(EnqueueOutboxError):
    """Raised when the encoded outbox payload exceeds the schema bound."""


@dataclass(frozen=True, slots=True)
class EnqueueRecord:
    """One outbox row to insert atomically with the ledger finalize."""

    task_id: UUID
    org_id: UUID
    agent_id: UUID
    session_id: UUID
    dedupe_key: str
    request_hash: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class OutboxReplay:
    """The replay identity of one unresolved outbox row."""

    task_id: UUID
    status: str
    request_hash: str


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def encode_compact_json(value: Any) -> bytes:
    """Encode ``value`` as compact UTF-8 JSON bytes."""
    return _compact_json(value).encode("utf-8")


def enqueue_response_body(task_id: UUID) -> bytes:
    """Return the stored 202 response body for ``task_id``."""
    return encode_compact_json({"task_id": str(task_id)})


def encode_outbox_payload(payload: dict[str, Any]) -> str:
    """Encode ``payload`` compactly, refusing anything over the schema bound.

    The SQL CHECK measures ``octet_length(payload::text)`` of the stored
    ``jsonb``, which uses ``", "`` and ``": "`` separators. Guard on the larger
    of compact UTF-8 and that spaced JSON text so an accepted payload cannot
    trip ``worker_enqueue_outbox_payload_check``.
    """
    encoded = _compact_json(payload)
    jsonb_text = json.dumps(payload, ensure_ascii=False)
    if max(
        len(encoded.encode("utf-8")),
        len(jsonb_text.encode("utf-8")),
    ) > MAX_OUTBOX_PAYLOAD_BYTES:
        raise OutboxPayloadTooLarge("worker enqueue payload exceeds the outbox bound")
    return encoded


def _outbox_error(exc: BaseException) -> EnqueueOutboxError:
    return EnqueueOutboxError(f"worker enqueue outbox unavailable: {type(exc).__name__}")


def _driver_attr(orig: object, name: str) -> object:
    """Read a driver error attribute from ``orig`` or the wrapped asyncpg error."""
    candidate = orig
    while candidate is not None:
        value = getattr(candidate, name, None)
        if value is not None:
            return value
        candidate = getattr(candidate, "__cause__", None)
    return None


def _insert_error(exc: IntegrityError) -> EnqueueOutboxError:
    orig = getattr(exc, "orig", None)
    sqlstate = _driver_attr(orig, "sqlstate")
    constraint = _driver_attr(orig, "constraint_name")
    if sqlstate == _UNIQUE_VIOLATION and constraint == _DEDUPE_CONSTRAINT:
        return EnqueueKeyConflict("worker enqueue key already has an outbox row")
    return EnqueueOutboxError("worker enqueue outbox rejected the insert")


class PostgresEnqueueOutbox:
    """Org-scoped outbox adapter for the enqueue request path."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        session_scope: Any | None = None,
        app_probe_scope: Any | None = None,
    ) -> None:
        self._session_scope = session_scope or (
            lambda org_id: session_as_app_org(session_factory, org_id)
        )
        self._app_probe_scope = app_probe_scope or (
            lambda: session_as_app(session_factory)
        )

    async def lookup(
        self, org_id: UUID, agent_id: UUID, dedupe_key: str
    ) -> OutboxReplay | None:
        """Return the unresolved row for the replay key, or ``None``."""
        params = {"p_org_id": org_id, "p_agent_id": agent_id, "p_dedupe_key": dedupe_key}
        try:
            async with self._session_scope(str(org_id)) as session:
                row = (
                    (await session.execute(_LOOKUP_OUTBOX_SQL, params))
                    .mappings()
                    .first()
                )
        except (SQLAlchemyError, OSError) as exc:
            raise _outbox_error(exc) from exc
        if row is None:
            return None
        return OutboxReplay(
            task_id=UUID(str(row["task_id"])),
            status=str(row["status"]),
            request_hash=str(row["request_hash"]),
        )

    async def commit_atomic(
        self,
        ledger: Any,
        claim: Any,
        record: EnqueueRecord,
        *,
        payload_json: str,
    ) -> bytes:
        """Insert the outbox row and finalize ``claim`` on one transaction."""
        body = enqueue_response_body(record.task_id)
        async with self._session_scope(str(record.org_id)) as session:
            await self._insert_row(session, record, payload_json)
            await ledger.finalize_in_transaction(
                session,
                claim,
                FinalizeSpec(status=ENQUEUE_RESPONSE_STATUS, response=body),
            )
        return body

    async def _insert_row(
        self, session: AsyncSession, record: EnqueueRecord, payload_json: str
    ) -> None:
        params = {
            "task_id": record.task_id,
            "org_id": record.org_id,
            "agent_id": record.agent_id,
            "session_id": record.session_id,
            "dedupe_key": record.dedupe_key,
            "request_hash": record.request_hash,
            "payload": payload_json,
        }
        try:
            await session.execute(_INSERT_OUTBOX_SQL, params)
        except IntegrityError as exc:
            raise _insert_error(exc) from exc
        except (SQLAlchemyError, OSError) as exc:
            raise _outbox_error(exc) from exc

    async def ping(self) -> None:
        """Verify the lookup function and grants the request identity needs."""
        try:
            async with self._app_probe_scope() as session:
                probe = (await session.execute(_PING_SQL)).mappings().one()
        except (SQLAlchemyError, OSError) as exc:
            raise _outbox_error(exc) from exc
        if not all(probe.values()):
            raise EnqueueOutboxError("worker enqueue outbox is not ready")


__all__ = [
    "ENQUEUE_RESPONSE_STATUS",
    "MAX_OUTBOX_PAYLOAD_BYTES",
    "EnqueueKeyConflict",
    "EnqueueOutboxError",
    "EnqueueRecord",
    "OutboxPayloadTooLarge",
    "OutboxReplay",
    "PostgresEnqueueOutbox",
    "encode_compact_json",
    "encode_outbox_payload",
    "enqueue_response_body",
]
