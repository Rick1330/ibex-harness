"""PostgreSQL request-idempotency ledger adapter (``request-idempotency-core.v1``).

This is the Python counterpart of the Go ``packages/idempotency`` ledger. It
claims, finalizes, and releases rows in ``ibex_core.idempotency_ledger`` with the
same concurrency semantics:

* ``claim`` inserts a ``claimed`` row (or loads the existing row under a row
  lock), returning ``owned`` / ``replay`` / ``conflict`` / ``in_progress`` /
  ``terminal_failed``. A reconciling row is always ``in_progress`` (never
  reclaimed or replayed) with a retry hint from ``reconcile_next_attempt_at``;
  a ``failed_terminal`` row is always ``terminal_failed`` (never reclaimed or
  replayed). A non-empty ``operation`` is persisted as ``operation_scope``.
* an expired ``claimed`` lease may be reclaimed; the previous owner's token
  version then fails ``finalize`` / ``release`` with ``LedgerConflictError``.
* ``finalize`` stores the terminal status and response for replay.
* ``release`` removes the caller's still-owned claim so a transient operation
  can be retried.
* ``heartbeat`` extends the lease of a row the caller still owns (matching
  version, organization, agent, key, request hash, and ``state='claimed'``)
  without changing its version. A stale owner cannot extend a claim that was
  reclaimed or finalized; an expired-but-unreclaimed claim's lease is revived,
  which is safe because reclaim bumps the version.

The org-scoped session scope is injectable so tests can pin the real
``ibex_app`` role (exercising RLS) without monkeypatching module globals.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import TextClause, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ibex_idempotency.sessions import (
    ProbeScope,
    SessionScope,
    default_org_scope,
    default_probe_scope,
)

LEDGER_LEASE_SECONDS = 120.0

_NIL_UUID = UUID(int=0)
_MAX_KEY_CHARS = 256
_MAX_OPERATION_CHARS = 128

# PostgreSQL SQLSTATE: the referenced agent (or org) does not exist.
_FOREIGN_KEY_VIOLATION = "23503"

KIND_OWNED = "owned"
KIND_REPLAY = "replay"
KIND_CONFLICT = "conflict"
KIND_IN_PROGRESS = "in_progress"
KIND_TERMINAL_FAILED = "terminal_failed"

# Terminal mutations share the same version/state fence, so they only differ in
# the statement and parameters.
_FINALIZE_CLAIM_SQL = text(
    """
    UPDATE ibex_core.idempotency_ledger
    SET state='finalized', status_code=:status, response_payload=:response,
        lease_expires_at=NULL, version=version+1, updated_at=NOW()
    WHERE id=:id AND organization_id=:org_id AND agent_id=:agent_id
      AND dedupe_key=:key AND request_hash=:request_hash
      AND version=:version AND state='claimed'
    """
)
_RELEASE_CLAIM_SQL = text(
    """
    DELETE FROM ibex_core.idempotency_ledger
    WHERE id=:id AND organization_id=:org_id AND agent_id=:agent_id
      AND dedupe_key=:key AND request_hash=:request_hash
      AND version=:version AND state='claimed'
    """
)
# Extend a live claim's lease without bumping version, so the owner's token
# stays valid for finalize/release. A reclaim or finalize bumps version (and a
# finalize changes state), so a stale owner's heartbeat matches zero rows.
_HEARTBEAT_CLAIM_SQL = text(
    """
    UPDATE ibex_core.idempotency_ledger
    SET lease_expires_at = NOW() + CAST(:lease AS interval), updated_at = NOW()
    WHERE id=:id AND organization_id=:org_id AND agent_id=:agent_id
      AND dedupe_key=:key AND request_hash=:request_hash
      AND version=:version AND state='claimed'
    """
)
# Read-only classification of one org's rows: the only bound parameter is the
# org, and the statement never mutates. Expired claims are counted, not reaped.
_INSPECT_ORG_SQL = text(
    """
    SELECT count(*) FILTER (WHERE state='claimed') AS claimed,
           count(*) FILTER (WHERE state='claimed' AND lease_expires_at <= NOW()) AS claimed_expired,
           count(*) FILTER (WHERE state='finalized') AS finalized,
           count(*) FILTER (WHERE state='reconciling') AS reconciling,
           count(*) FILTER (WHERE state='failed_terminal') AS failed_terminal,
           count(*) FILTER (
               WHERE state NOT IN ('claimed','finalized','reconciling','failed_terminal')
           ) AS unsupported
    FROM ibex_core.idempotency_ledger
    WHERE organization_id = :org_id
    """
)
# Whether the org is under an active legal hold (ibex_core.legal_holds, 000037:
# a hold is active while cleared_at IS NULL). ibex_app holds SELECT from 000037
# and the table's RLS policy scopes the read, but the org predicate stays
# explicit. Read-only, like the counts.
_INSPECT_ORG_HELD_SQL = text(
    """
    SELECT EXISTS (
        SELECT 1
        FROM ibex_core.legal_holds
        WHERE org_id = :org_id
          AND cleared_at IS NULL
    ) AS held
    """
)


class LedgerError(RuntimeError):
    """Raised when the durable ledger cannot admit or persist a mutation."""


class LedgerValidationError(LedgerError):
    """Raised when the ledger rejects an invalid claim input or token."""


class LedgerConflictError(LedgerError):
    """Raised when a stale owner attempts to finalize or release a claim."""


@dataclass(frozen=True, slots=True)
class ClaimPrincipal:
    """Tenant and agent scope for one ledger claim."""

    org_id: UUID
    agent_id: UUID


@dataclass(frozen=True, slots=True)
class ClaimRequest:
    """Input for one claim: principal, dedupe key, request hash, optional scope."""

    principal: ClaimPrincipal
    key: str
    request_hash: str
    operation: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimToken:
    claim_id: UUID
    org_id: UUID
    agent_id: UUID
    key: str
    request_hash: str
    version: int


@dataclass(frozen=True, slots=True)
class FinalizeSpec:
    """Terminal status/response for one finalize, plus an optional prepare hook.

    ``prepare`` runs on the finalizing transaction and its returned bytes are
    stored instead of ``response``.
    """

    status: int
    response: bytes
    prepare: Callable[[AsyncSession], Awaitable[bytes]] | None = None


@dataclass(frozen=True, slots=True)
class ClaimOutcome:
    kind: str
    claim: ClaimToken | None = None
    status: int | None = None
    response: bytes | None = None
    retry_after: int | None = None


@dataclass(frozen=True, slots=True)
class LedgerInspection:
    """Read-only state counts for one org's ledger rows.

    ``reconciling`` and ``failed_terminal`` are reported separately because the
    runtime resolves them to in-progress and terminal-failure outcomes rather
    than rejecting them. ``unsupported`` counts only states the adapters do not
    recognise. ``held`` reports an active legal hold for the org, which the
    retention sweep honours.
    """

    claimed: int
    claimed_expired: int
    finalized: int
    unsupported: int
    held: bool
    reconciling: int = 0
    failed_terminal: int = 0


@dataclass(frozen=True, slots=True)
class _ResolveContext:
    org_id: UUID
    agent_id: UUID
    key: str
    request_hash: str
    lease: timedelta
    session: AsyncSession
    operation: str | None = None


class PostgresIdempotencyLedger:
    """Async adapter for the tenant-scoped ledger table.

    Supports claim, version-fenced heartbeat, finalize, and release. The
    heartbeat matches a still-owned row (version, organization, agent, key,
    request hash, and ``state='claimed'``) and revives its lease even if it
    expired but was not yet reclaimed; reclaim bumps the version, so a stale
    owner cannot match. The heartbeat interval is one third of the lease (with
    a 1-second floor) so a healthy owner refreshes the lease well before it can
    expire.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        lease_seconds: float = LEDGER_LEASE_SECONDS,
        session_scope: SessionScope | None = None,
        probe_scope: ProbeScope | None = None,
    ) -> None:
        self._factory = session_factory
        self._lease_seconds = max(1.0, lease_seconds)
        self._session_scope = session_scope or default_org_scope(session_factory)
        self._probe_scope = probe_scope or default_probe_scope(session_factory)

    async def ping(self) -> None:
        """Verify the ledger table is present and writable without a tenant claim."""
        try:
            async with self._probe_scope() as session:
                result = await session.execute(
                    text(
                        """
                        SELECT to_regclass('ibex_core.idempotency_ledger') IS NOT NULL AS table_exists,
                               has_table_privilege(current_user, 'ibex_core.idempotency_ledger', 'SELECT') AS can_select,
                               has_table_privilege(current_user, 'ibex_core.idempotency_ledger', 'INSERT') AS can_insert,
                               has_table_privilege(current_user, 'ibex_core.idempotency_ledger', 'UPDATE') AS can_update,
                               has_table_privilege(current_user, 'ibex_core.idempotency_ledger', 'DELETE') AS can_delete
                        """
                    )  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                )
                probe = result.mappings().one()
                if not all(probe.values()):
                    raise LedgerError("idempotency ledger is not ready")
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc

    async def inspect_org(self, org_id: UUID) -> LedgerInspection:
        """Count one org's ledger states without mutating anything.

        Runs through the same RLS-pinned org session as the mutating methods,
        with an explicit ``organization_id`` predicate. Expired claims are
        reported only: deleting or reconciling them is an owner-policy
        decision, not something this adapter does.
        """
        if org_id == _NIL_UUID:
            raise LedgerValidationError("invalid idempotency claim")
        try:
            async with self._session_scope(str(org_id)) as session:
                row = (
                    (await session.execute(_INSPECT_ORG_SQL, {"org_id": org_id}))
                    .mappings()
                    .one()
                )
                held_row = (
                    (await session.execute(_INSPECT_ORG_HELD_SQL, {"org_id": org_id}))
                    .mappings()
                    .one()
                )
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc
        return LedgerInspection(
            claimed=int(row["claimed"]),
            claimed_expired=int(row["claimed_expired"]),
            finalized=int(row["finalized"]),
            unsupported=int(row["unsupported"]),
            held=bool(held_row["held"]),
            reconciling=int(row["reconciling"]),
            failed_terminal=int(row["failed_terminal"]),
        )

    async def claim(self, request: ClaimRequest) -> ClaimOutcome:
        org_id = request.principal.org_id
        agent_id = request.principal.agent_id
        key = request.key.strip()
        request_hash = request.request_hash.strip()
        operation = _normalize_operation(request.operation)
        _validate_claim(org_id, agent_id, key, request_hash)
        lease = self._lease_interval()
        try:
            async with self._session_scope(str(org_id)) as session:
                context = _ResolveContext(
                    org_id=org_id,
                    agent_id=agent_id,
                    key=key,
                    request_hash=request_hash,
                    lease=lease,
                    session=session,
                    operation=operation,
                )
                row, fresh = await self._insert_or_load(context)
                if row is None:
                    raise LedgerError("idempotency ledger row disappeared")
                return await self._resolve_row(row, fresh=fresh, context=context)
        except IntegrityError as exc:
            raise _as_ledger_error(exc) from exc
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc

    async def _insert_or_load(self, context: _ResolveContext) -> tuple[Any, bool]:
        inserted = (
            (
                await context.session.execute(
                    text(
                        """
                    INSERT INTO ibex_core.idempotency_ledger
                      (organization_id, agent_id, dedupe_key, request_hash,
                       state, lease_expires_at, operation_scope)
                    VALUES (:org_id, :agent_id, :key, :request_hash,
                            'claimed', NOW() + CAST(:lease AS interval),
                            :operation_scope)
                    ON CONFLICT (organization_id, agent_id, dedupe_key) DO NOTHING
                    RETURNING id, request_hash, state, status_code,
                              response_payload, lease_expires_at, version,
                              reconcile_next_attempt_at
                    """
                    ),
                    {
                        "org_id": context.org_id,
                        "agent_id": context.agent_id,
                        "key": context.key,
                        "request_hash": context.request_hash,
                        "lease": context.lease,
                        "operation_scope": context.operation,
                    },
                )
            )
            .mappings()
            .first()
        )
        if inserted is not None:
            return inserted, True
        loaded = (
            (
                await context.session.execute(
                    text(
                        """
                    SELECT id, request_hash, state, status_code,
                           response_payload, lease_expires_at, version,
                           reconcile_next_attempt_at
                    FROM ibex_core.idempotency_ledger
                    WHERE organization_id=:org_id AND agent_id=:agent_id
                      AND dedupe_key=:key
                    FOR UPDATE
                    """
                    ),
                    {
                        "org_id": context.org_id,
                        "agent_id": context.agent_id,
                        "key": context.key,
                    },
                )
            )
            .mappings()
            .first()
        )
        return loaded, False

    async def _resolve_row(
        self,
        row: Any,
        *,
        fresh: bool,
        context: _ResolveContext,
    ) -> ClaimOutcome:
        claim = _claim_from_row(row, context)
        if row["request_hash"] != context.request_hash:
            return ClaimOutcome(kind=KIND_CONFLICT, claim=claim)
        if fresh:
            return ClaimOutcome(kind=KIND_OWNED, claim=claim)
        return await self._resolve_existing_row(row, claim, context)

    async def _resolve_existing_row(
        self, row: Any, claim: ClaimToken, context: _ResolveContext
    ) -> ClaimOutcome:
        state = row["state"]
        if state == "finalized":
            return ClaimOutcome(
                kind=KIND_REPLAY,
                claim=claim,
                status=int(row["status_code"]),
                response=bytes(row["response_payload"]),
            )
        if state == "reconciling":
            return ClaimOutcome(
                kind=KIND_IN_PROGRESS,
                claim=claim,
                retry_after=_retry_after(row["reconcile_next_attempt_at"]),
            )
        if state == "failed_terminal":
            return ClaimOutcome(kind=KIND_TERMINAL_FAILED, claim=claim)
        if state != "claimed" or row["lease_expires_at"] is None:
            raise LedgerError(f"unsupported ledger state {state!r}")
        return await self._resolve_claimed_row(row, claim, context)

    async def _resolve_claimed_row(
        self, row: Any, claim: ClaimToken, context: _ResolveContext
    ) -> ClaimOutcome:
        expires = row["lease_expires_at"]
        remaining = expires.timestamp() - time.time()
        if remaining > 0:
            return ClaimOutcome(
                kind=KIND_IN_PROGRESS, claim=claim, retry_after=_retry_after(expires)
            )
        return await self._reclaim(row, claim, context)

    async def _reclaim(self, row: Any, claim: ClaimToken, context: _ResolveContext) -> ClaimOutcome:
        reclaimed = await context.session.execute(
            text(
                """
                    UPDATE ibex_core.idempotency_ledger
                    SET lease_expires_at=NOW()+CAST(:lease AS interval),
                        version=version+1, updated_at=NOW()
                    WHERE id=:id AND organization_id=:org_id AND agent_id=:agent_id
                      AND dedupe_key=:key AND request_hash=:request_hash
                      AND state='claimed' AND lease_expires_at <= NOW()
                    RETURNING version
                    """
            ),
            {
                "lease": context.lease,
                "id": row["id"],
                "org_id": context.org_id,
                "agent_id": context.agent_id,
                "key": context.key,
                "request_hash": context.request_hash,
            },
        )
        row = reclaimed.mappings().first()
        if row is None:
            return ClaimOutcome(kind=KIND_IN_PROGRESS, claim=claim, retry_after=1)
        return ClaimOutcome(
            kind=KIND_OWNED,
            claim=ClaimToken(
                claim_id=claim.claim_id,
                org_id=claim.org_id,
                agent_id=claim.agent_id,
                key=claim.key,
                request_hash=claim.request_hash,
                version=int(row["version"]),
            ),
        )

    async def finalize(
        self,
        claim: ClaimToken,
        *,
        status: int,
        response: bytes,
        prepare: Callable[[AsyncSession], Awaitable[bytes]] | None = None,
    ) -> None:
        """Store the terminal response for replay.

        ``prepare`` runs inside the same transaction as the ledger write and
        returns the bytes to store. The memory service uses it to serialize a
        create's finalization against a concurrent forget: it locks the created
        row ``FOR SHARE`` (which conflicts with forget's tombstone ``UPDATE``)
        and returns a content-free marker when the row is already erased.
        """
        _validate_claim_token(claim)
        params = _claim_params(claim) | {"status": status, "response": response}
        if prepare is None:
            await self._mutate_claim(claim, _FINALIZE_CLAIM_SQL, params)
            return
        try:
            async with self._session_scope(str(claim.org_id)) as session:
                params["response"] = await _run_prepare(session, prepare)
                await _execute_claim_mutation(session, _FINALIZE_CLAIM_SQL, params)
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc

    async def finalize_in_transaction(
        self,
        session: AsyncSession,
        claim: ClaimToken,
        spec: FinalizeSpec,
    ) -> None:
        """Finalize ``claim`` on the caller's open transaction.

        The caller owns the transaction: this never begins, commits, or rolls
        back. ``spec.prepare`` runs on the supplied session before the
        fence-checked update and replaces the stored response bytes. The
        management API runs the mutation and this ledger write on one
        org-scoped session so a finalize or commit failure rolls back both.
        """
        _validate_claim_token(claim)
        params = _claim_params(claim) | {
            "status": spec.status,
            "response": spec.response,
        }
        if spec.prepare is not None:
            params["response"] = await _run_prepare(session, spec.prepare)
        await _execute_claim_mutation(session, _FINALIZE_CLAIM_SQL, params)

    async def release(self, claim: ClaimToken) -> None:
        _validate_claim_token(claim)
        await self._mutate_claim(claim, _RELEASE_CLAIM_SQL, _claim_params(claim))

    async def heartbeat(self, claim: ClaimToken) -> bool:
        """Extend the lease of a still-owned claim.

        Matches only a row the caller still owns: matching version,
        organization, agent, key, request hash, and ``state='claimed'``. An
        expired-but-unreclaimed claim's lease is revived; that is safe because
        reclaim bumps ``version`` (and finalize bumps it and changes state), so
        a stale owner cannot match. Returns ``True`` when the fenced update
        matched the row and ``False`` when the claim is no longer owned
        (reclaimed, finalized, or released). Does not bump ``version``, so the
        owner's :class:`ClaimToken` stays valid for finalize and release.
        """
        _validate_claim_token(claim)
        params = _claim_params(claim) | {"lease": self._lease_interval()}
        try:
            async with self._session_scope(str(claim.org_id)) as session:
                result = await session.execute(_HEARTBEAT_CLAIM_SQL, params)
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc
        return result.rowcount == 1

    @property
    def lease_seconds(self) -> float:
        """The configured claim lease in seconds."""
        return self._lease_seconds

    @property
    def heartbeat_interval_seconds(self) -> float:
        """Delay between claim-lease heartbeats: ``lease / 3``, at least 1s."""
        return max(1.0, self._lease_seconds / 3.0)

    async def _mutate_claim(
        self, claim: ClaimToken, statement: TextClause, params: dict[str, Any]
    ) -> None:
        try:
            async with self._session_scope(str(claim.org_id)) as session:
                await _execute_claim_mutation(session, statement, params)
        except (SQLAlchemyError, OSError) as exc:
            raise _unavailable_error(exc) from exc

    def _lease_interval(self) -> timedelta:
        return timedelta(seconds=self._lease_seconds)


async def _execute_claim_mutation(
    session: AsyncSession, statement: TextClause, params: dict[str, Any]
) -> None:
    """Run one fence-checked claim statement on ``session`` and map failures.

    Shared by finalize, finalize-in-transaction, and release so the SQL fence
    and its error contract cannot drift between the in-transaction and
    dedicated-session callers.
    """
    try:
        result = await session.execute(statement, params)
    except (SQLAlchemyError, OSError) as exc:
        raise _unavailable_error(exc) from exc
    if result.rowcount != 1:
        raise LedgerConflictError("claim is no longer owned")


def _as_ledger_error(exc: IntegrityError) -> LedgerError:
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if sqlstate == _FOREIGN_KEY_VIOLATION:
        return LedgerValidationError("idempotency ledger claim references unknown rows")
    return LedgerError("idempotency ledger rejected claim")


def _unavailable_error(exc: BaseException) -> LedgerError:
    """Map any driver/connection failure to a fail-closed ``LedgerError``.

    Without this, a refused connection or timed-out query escapes as a raw
    ``OperationalError`` (or an ``OSError`` / ``TimeoutError`` from pool
    checkout); callers that only catch ``LedgerError`` would then surface a 500
    instead of the intended 503 ``IDEMPOTENCY_UNAVAILABLE``.
    """
    return LedgerError(f"idempotency ledger unavailable: {type(exc).__name__}")


def _retry_after(deadline: Any) -> int:
    """Seconds until ``deadline``, at least 1, or 1 when it is missing/past."""
    if deadline is None:
        return 1
    remaining = deadline.timestamp() - time.time()
    if remaining <= 0:
        return 1
    return max(1, int(remaining) + 1)


def _normalize_operation(operation: str | None) -> str | None:
    """Trim an optional server-assigned operation scope, mapping blank to NULL."""
    if operation is None:
        return None
    normalized = operation.strip()
    if not normalized:
        return None
    if len(normalized) > _MAX_OPERATION_CHARS:
        raise LedgerValidationError("invalid idempotency operation scope")
    return normalized


def _valid_claim(org_id: UUID, agent_id: UUID, key: str, request_hash: str) -> bool:
    """Mirror the Go ledger's ``validClaim``: non-nil ids and bounded, non-blank text."""
    return (
        org_id != _NIL_UUID
        and agent_id != _NIL_UUID
        and bool(key.strip())
        and bool(request_hash.strip())
        and len(key) <= _MAX_KEY_CHARS
    )


def _validate_claim(org_id: UUID, agent_id: UUID, key: str, request_hash: str) -> None:
    if not _valid_claim(org_id, agent_id, key, request_hash):
        raise LedgerValidationError("invalid idempotency claim")


def _validate_claim_token(claim: ClaimToken) -> None:
    if claim.claim_id == _NIL_UUID or claim.version <= 0:
        raise LedgerValidationError("invalid idempotency claim")
    _validate_claim(claim.org_id, claim.agent_id, claim.key, claim.request_hash)


async def _run_prepare(
    session: AsyncSession, prepare: Callable[[AsyncSession], Awaitable[bytes]]
) -> bytes:
    try:
        return await prepare(session)
    except (SQLAlchemyError, OSError) as exc:
        raise _unavailable_error(exc) from exc


def _claim_from_row(row: Any, context: _ResolveContext) -> ClaimToken:
    return ClaimToken(
        claim_id=row["id"],
        org_id=context.org_id,
        agent_id=context.agent_id,
        key=context.key,
        request_hash=row["request_hash"],
        version=int(row["version"]),
    )


def _claim_params(claim: ClaimToken) -> dict[str, Any]:
    return {
        "id": claim.claim_id,
        "org_id": claim.org_id,
        "agent_id": claim.agent_id,
        "key": claim.key,
        "request_hash": claim.request_hash,
        "version": claim.version,
    }


__all__ = [
    "KIND_CONFLICT",
    "KIND_IN_PROGRESS",
    "KIND_OWNED",
    "KIND_REPLAY",
    "KIND_TERMINAL_FAILED",
    "LEDGER_LEASE_SECONDS",
    "ClaimOutcome",
    "ClaimPrincipal",
    "ClaimRequest",
    "ClaimToken",
    "FinalizeSpec",
    "LedgerConflictError",
    "LedgerError",
    "LedgerInspection",
    "LedgerValidationError",
    "PostgresIdempotencyLedger",
]
