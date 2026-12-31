"""PostgreSQL memory lifecycle fencing and redacted outbox persistence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.memory_keys import HOT_CACHE_STORE, OBJECT_CACHE_STORE
from app.erased_response import ERASED_MARKER_TEXT
from app.exceptions import (
    LegalHoldActiveError,
    MemoryNotFoundError,
    MemoryOrganizationUnavailableError,
    StaleLifecycleError,
)
from app.org_context import set_service_org


@dataclass(frozen=True, slots=True)
class ExtractionSessionFence:
    """Expected source-session state for one extraction memory write."""

    org_id: UUID
    agent_id: UUID
    session_id: UUID | None
    expected_revision: int | None


@dataclass(frozen=True, slots=True)
class MemoryLifecycleEvent:
    """Redacted event metadata persisted with the corresponding mutation."""

    org_id: UUID
    memory_id: UUID
    revision: int
    event_type: str
    occurred_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ForgetMemory:
    """Tenant-scoped forget request with its expected memory revision."""

    org_id: UUID
    agent_id: UUID
    memory_id: UUID
    expected_revision: int


@dataclass(frozen=True, slots=True)
class ForgetCacheScope:
    """The Redis addresses a forget must clear.

    The addresses are derived from ``(org_id, agent_id, memory_id)`` even when no
    cache writer is configured: an absent ref means "not recorded", never "proved
    absent", and a deployment that lost its cache configuration would otherwise
    leave entries nothing sweeps. The worker reports ``failed`` when it reaches a
    ref and Redis is unconfigured, which is honest about what it cannot prove.

    The keys are passed in rather than derived here so the key format has one
    definition (``app.cache.memory_keys``) and this transaction only records the
    addresses a producer handed it — the same contract as the object-store and
    session-event refs written by the capture task.
    """

    object_keys: tuple[str, ...] = ()
    hot_keys: tuple[str, ...] = ()

    def refs(self) -> tuple[tuple[str, str], ...]:
        """``(store, locator)`` pairs for the cache artifact refs."""
        return (
            *((OBJECT_CACHE_STORE, key) for key in self.object_keys),
            *((HOT_CACHE_STORE, key) for key in self.hot_keys),
        )


#: Shared default: a caller that records no cache address. The route derives the
#: real addresses; this stays the immutable default for any other caller.
NO_CACHE_SCOPE = ForgetCacheScope()


#: Durable per-memory lifecycle outbox event names. Module-level constants so
#: the contract registry can derive the event family from this source.
LIFECYCLE_EVENT_CREATED = "created"
LIFECYCLE_EVENT_QUARANTINED = "quarantined"
LIFECYCLE_EVENT_CONTENT_UPDATED = "content_updated"
LIFECYCLE_EVENT_SUPERSEDED = "superseded"
LIFECYCLE_EVENT_FORGOTTEN = "forgotten"
LIFECYCLE_EVENT_EXPIRED = "expired"
LIFECYCLE_EVENT_PURGED = "purged"

_EVENT_TYPES = frozenset(
    {
        LIFECYCLE_EVENT_CREATED,
        LIFECYCLE_EVENT_QUARANTINED,
        LIFECYCLE_EVENT_CONTENT_UPDATED,
        LIFECYCLE_EVENT_SUPERSEDED,
        LIFECYCLE_EVENT_FORGOTTEN,
        LIFECYCLE_EVENT_EXPIRED,
        LIFECYCLE_EVENT_PURGED,
    }
)

_ADVISORY_LOCK_SQL = "SELECT pg_advisory_xact_lock_shared(hashtext(CAST(:org_id AS text)))"

_ACTIVE_LEGAL_HOLD_SQL = """
    SELECT 1
    FROM ibex_core.legal_holds
    WHERE org_id = :org_id AND cleared_at IS NULL
    LIMIT 1
"""

_ORG_STATUS_SQL = """
    SELECT status, deleted_at
    FROM ibex_core.organizations
    WHERE id = :org_id
    FOR SHARE
"""

_SESSION_FENCE_SQL = """
    SELECT agent_id, status, deleted_at, lifecycle_revision
    FROM ibex_core.sessions
    WHERE id = :session_id AND org_id = :org_id
    FOR UPDATE
"""

_INSERT_EVENT_SQL = """
    INSERT INTO ibex_core.memory_lifecycle_outbox (
        org_id, memory_id, revision, schema_version, event_type, occurred_at
    ) VALUES (
        :org_id, :memory_id, :revision, 1, :event_type, :occurred_at
    )
"""

_INSERT_LEDGER_SQL = """
    INSERT INTO ibex_core.memory_revision_ledger (
        org_id, memory_id, revision, schema_version, event_type, occurred_at
    ) VALUES (
        :org_id, :memory_id, :revision, 1, :event_type, :occurred_at
    )
"""

_MEMORY_SOURCE_SESSION_SQL = """
    SELECT session_id
    FROM ibex_core.memories
    WHERE id = :memory_id AND org_id = :org_id AND agent_id = :agent_id
"""

_LOCK_SOURCE_SESSION_SQL = """
    SELECT id
    FROM ibex_core.sessions
    WHERE id = :session_id AND org_id = :org_id AND agent_id = :agent_id
    FOR UPDATE
"""

_LOCK_FORGET_TARGET_SQL = """
    SELECT lifecycle_revision, tombstoned
    FROM ibex_core.memories
    WHERE id = :memory_id AND org_id = :org_id AND agent_id = :agent_id
    FOR UPDATE
"""

_TOMBSTONE_SQL = """
    UPDATE ibex_core.memories
    SET status = 'deleted',
        deleted_at = COALESCE(deleted_at, NOW()),
        tombstoned = TRUE,
        content = '[forgotten]',
        content_hash = md5(random()::text) || md5(random()::text),
        content_tokens = 0,
        metadata = '{}'::jsonb,
        pii_detected = FALSE,
        pii_redacted = FALSE,
        confidence = 0.80,
        usefulness_score = 0.50,
        retrieval_count = 0,
        last_retrieved_at = NULL,
        superseded_by = NULL,
        merged_into = NULL,
        embedding = NULL,
        embedding_model = NULL,
        embedding_dim = NULL,
        updated_at = NOW()
    WHERE id = :memory_id
      AND org_id = :org_id
      AND agent_id = :agent_id
      AND lifecycle_revision = :expected_revision
      AND tombstoned = FALSE
    RETURNING lifecycle_revision
"""

# Forget is erasure, not only suppression: every child row that can carry or
# point at the content goes in the same transaction as the tombstone.
_ERASE_MEMORY_CHILDREN_SQL: tuple[str, ...] = (
    "DELETE FROM ibex_core.memory_labels WHERE memory_id = :memory_id AND org_id = :org_id",
    "DELETE FROM ibex_core.memory_feedback WHERE memory_id = :memory_id AND org_id = :org_id",
    (
        "DELETE FROM ibex_core.memory_relationships"
        " WHERE org_id = :org_id"
        " AND (source_memory_id = :memory_id OR target_memory_id = :memory_id)"
    ),
    (
        "DELETE FROM ibex_core.memory_conflict_escalations"
        " WHERE org_id = :org_id"
        " AND (new_memory_id = :memory_id OR candidate_memory_id = :memory_id)"
    ),
    # The create response is stored idempotently and contains the memory's
    # content. Scrub it in place, matched on the created memory's id — never on a
    # substring of the body, because another create's response can list this id
    # as a near-duplicate. A replay returns a content-free stub instead of
    # re-creating the erased memory.
    (
        "UPDATE ibex_core.idempotency_ledger"
        " SET response_payload = convert_to(CAST(:erased_marker AS text), 'UTF8')"
        " WHERE organization_id = :org_id"
        " AND response_payload IS NOT NULL"
        " AND pg_input_is_valid(convert_from(response_payload, 'UTF8'), 'jsonb')"
        " AND (convert_from(response_payload, 'UTF8')::jsonb #>> '{data,id}') = :memory_id_text"
    ),
)

_ADVANCE_SESSION_SQL = """
    UPDATE ibex_core.sessions
    SET lifecycle_revision = lifecycle_revision + 1
    WHERE id = :session_id AND org_id = :org_id AND agent_id = :agent_id
"""

# The cache addresses are recorded in the forget transaction, not after it: the
# consumer can only erase a store whose copy a producer recorded, and a request
# that commits the tombstone and then dies before its cache eviction must still
# leave the consumer a way to reach the cache. ON CONFLICT DO NOTHING makes a
# retried forget write no second ref; the unique key is (org, memory, store,
# locator).
_INSERT_CACHE_REFS_SQL = """
    INSERT INTO ibex_core.memory_artifact_refs (org_id, memory_id, store, locator)
    SELECT CAST(:org_id AS uuid),
           CAST(:memory_id AS uuid),
           ref.store,
           ref.locator
      FROM jsonb_to_recordset(CAST(:refs AS jsonb)) AS ref(store text, locator text)
    ON CONFLICT DO NOTHING
"""


def _memory_scope_params(request: ForgetMemory) -> dict[str, object]:
    return {
        "memory_id": str(request.memory_id),
        "org_id": str(request.org_id),
        "agent_id": str(request.agent_id),
    }


def _session_scope_params(request: ForgetMemory, session_id: UUID) -> dict[str, object]:
    return {
        "session_id": str(session_id),
        "org_id": str(request.org_id),
        "agent_id": str(request.agent_id),
    }


async def _execute(
    session: AsyncSession, statement: str, params: dict[str, object]
) -> None:
    await session.execute(text(statement), params)


async def _fetch_mapping(
    session: AsyncSession, statement: str, params: dict[str, object]
):
    result = await session.execute(text(statement), params)
    return result.mappings().one_or_none()


async def _fetch_uuid(
    session: AsyncSession, statement: str, params: dict[str, object]
) -> UUID | None:
    value = (await session.execute(text(statement), params)).scalar_one_or_none()
    return UUID(str(value)) if value is not None else None


async def lock_organization_for_memory_write(session: AsyncSession, org_id: UUID) -> None:
    """Serialize memory mutations against org purge and reject cancelled orgs."""
    await set_service_org(session, org_id)
    await _execute(session, _ADVISORY_LOCK_SQL, {"org_id": str(org_id)})
    row = await _fetch_mapping(session, _ORG_STATUS_SQL, {"org_id": str(org_id)})
    if row is None or row["status"] == "cancelled" or row["deleted_at"] is not None:
        raise MemoryOrganizationUnavailableError()


def _validate_session_fence_revision(fence: ExtractionSessionFence) -> bool:
    """Return True when the fence carries no session and needs no verification."""
    if fence.session_id is None:
        if fence.expected_revision is not None:
            raise StaleLifecycleError("session revision supplied without session_id")
        return True
    if fence.expected_revision is None or fence.expected_revision < 1:
        raise StaleLifecycleError("expected session lifecycle revision is required")
    return False


async def require_extraction_session(
    session: AsyncSession, fence: ExtractionSessionFence
) -> None:
    """Lock and verify the source session in the memory-write transaction."""
    if _validate_session_fence_revision(fence):
        return
    await set_service_org(session, fence.org_id)
    row = await _fetch_mapping(
        session,
        _SESSION_FENCE_SQL,
        {"session_id": str(fence.session_id), "org_id": str(fence.org_id)},
    )
    if not _matches_session_fence(row, fence):
        raise StaleLifecycleError("source session lifecycle revision is stale or ineligible")


def _matches_session_fence(row, fence: ExtractionSessionFence) -> bool:
    if row is None:
        return False
    if str(row["agent_id"]) != str(fence.agent_id):
        return False
    if row["status"] != "completed" or row["deleted_at"] is not None:
        return False
    return int(row["lifecycle_revision"]) == fence.expected_revision


async def enqueue_memory_lifecycle_event(
    session: AsyncSession, event: MemoryLifecycleEvent
) -> None:
    """Persist the outbox event and append-only ledger row in the caller's transaction."""
    if event.revision < 1:
        raise ValueError("memory lifecycle revision must be positive")
    if event.event_type not in _EVENT_TYPES:
        raise ValueError("unsupported memory lifecycle event type")
    params = {
        "org_id": str(event.org_id),
        "memory_id": str(event.memory_id),
        "revision": event.revision,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at or datetime.now(tz=UTC),
    }
    await _execute(session, _INSERT_EVENT_SQL, params)
    await _execute(session, _INSERT_LEDGER_SQL, params)


async def forget_memory_session(
    session: AsyncSession,
    request: ForgetMemory,
    *,
    cache_scope: ForgetCacheScope = NO_CACHE_SCOPE,
) -> int:
    """Tombstone one scoped memory and fence extraction from its source session."""
    if request.expected_revision < 1:
        raise StaleLifecycleError("expected memory lifecycle revision must be positive")
    await lock_organization_for_memory_write(session, request.org_id)

    # Resolve and lock the target first: a 404 for an unknown or out-of-scope
    # memory, then the hold refusal. The reverse order would let any
    # `memory:write` token probe the organization's legal-hold state with an id
    # it cannot read.
    source_session_id = await _resolve_source_session(session, request)
    await _require_forget_target(session, request)
    await _require_no_active_hold(session, request.org_id)
    new_revision = await _tombstone_memory(session, request)
    await _erase_memory_children(session, request)
    await _record_cache_refs(session, request, cache_scope)
    if source_session_id is not None:
        await _advance_source_session_revision(session, request, source_session_id)
    await enqueue_memory_lifecycle_event(
        session,
        MemoryLifecycleEvent(
            org_id=request.org_id,
            memory_id=request.memory_id,
            revision=new_revision,
            event_type=LIFECYCLE_EVENT_FORGOTTEN,
        ),
    )
    return new_revision


async def _record_cache_refs(
    session: AsyncSession, request: ForgetMemory, cache_scope: ForgetCacheScope
) -> None:
    """Record the cache addresses the erasure consumer must reach.

    Nothing is written when no cache is configured: an empty scope means this
    deployment has no Redis cache, so there is no copy and the consumer reports
    ``not_applicable`` rather than a purge of an address that never existed.
    """
    refs = cache_scope.refs()
    if not refs:
        return
    await session.execute(
        text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
            _INSERT_CACHE_REFS_SQL
        ),
        {
            "org_id": str(request.org_id),
            "memory_id": str(request.memory_id),
            "refs": json.dumps(
                [{"store": store, "locator": locator} for store, locator in refs]
            ),
        },
    )


async def _require_no_active_hold(session: AsyncSession, org_id: UUID) -> None:
    """Refuse erasure while a legal hold preserves the organization's data."""
    held = await session.execute(
        text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
            _ACTIVE_LEGAL_HOLD_SQL
        ),
        {"org_id": org_id},
    )
    if held.scalar_one_or_none() is not None:
        raise LegalHoldActiveError()


async def _erase_memory_children(session: AsyncSession, request: ForgetMemory) -> None:
    """Remove every child row that can carry or point at the forgotten content."""
    params = {
        "org_id": request.org_id,
        "memory_id": request.memory_id,
        "memory_id_text": str(request.memory_id),
        "erased_marker": ERASED_MARKER_TEXT,
    }
    for statement in _ERASE_MEMORY_CHILDREN_SQL:
        await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                statement
            ),
            params,
        )


async def _resolve_source_session(
    session: AsyncSession, request: ForgetMemory
) -> UUID | None:
    source_session_id = await _memory_source_session_id(session, request)
    if source_session_id is None:
        return None
    return await _lock_source_session(session, request, source_session_id)


async def _require_forget_target(session: AsyncSession, request: ForgetMemory) -> None:
    row = await _lock_forget_target(session, request)
    if row is None:
        raise MemoryNotFoundError()
    if bool(row["tombstoned"]) or int(row["lifecycle_revision"]) != request.expected_revision:
        raise StaleLifecycleError("memory lifecycle revision is stale")


async def _memory_source_session_id(
    session: AsyncSession, request: ForgetMemory
) -> UUID | None:
    return await _fetch_uuid(session, _MEMORY_SOURCE_SESSION_SQL, _memory_scope_params(request))


async def _lock_source_session(
    session: AsyncSession, request: ForgetMemory, session_id: UUID
) -> UUID | None:
    return await _fetch_uuid(
        session, _LOCK_SOURCE_SESSION_SQL, _session_scope_params(request, session_id)
    )


async def _lock_forget_target(session: AsyncSession, request: ForgetMemory):
    return await _fetch_mapping(session, _LOCK_FORGET_TARGET_SQL, _memory_scope_params(request))


async def _tombstone_memory(session: AsyncSession, request: ForgetMemory) -> int:
    params = _memory_scope_params(request)
    params["expected_revision"] = request.expected_revision
    updated = await _fetch_mapping(session, _TOMBSTONE_SQL, params)
    if updated is None:
        raise StaleLifecycleError("memory lifecycle revision changed during forget")
    return int(updated["lifecycle_revision"])


async def _advance_source_session_revision(
    session: AsyncSession, request: ForgetMemory, session_id: UUID
) -> None:
    """Invalidate workers that captured the pre-forget source-session revision."""
    await _execute(
        session, _ADVANCE_SESSION_SQL, _session_scope_params(request, session_id)
    )
