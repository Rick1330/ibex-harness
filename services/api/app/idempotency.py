"""Ledger-backed request idempotency for agent management mutations.

The optional ``Idempotency-Key`` header admits a mutation through the shared
PostgreSQL ledger (``request-idempotency-core.v1``). A claim is scoped to
``(token.org_id, agent_id, key)`` where ``agent_id`` is the *addressed
resource* -- the agent named in the path -- and never an actor identity: the
ledger has no user or token dimension. The ledger's agent foreign key is on the
agent id alone, so the target agent is resolved under the caller's organization
before any claim is attempted: a foreign or absent agent keeps returning the
existing 404 and no ledger row is written, and a caller org can never be paired
with another tenant's agent id.

The request fingerprint binds the claim to the server-assigned route template
(never a caller-supplied path) and to the canonical request payload, so the
same key used on a different operation or with a different body is rejected
instead of replaying an unrelated response.

Only a successful (2xx) handler result is finalized for replay. The handler's
mutation and the ledger finalize run in one request transaction and commit
together, so a finalize failure, or a pre-commit database/connection failure,
rolls back the mutation, releases the claim, returns 503, and lets the same key
be retried. A database/connection error on the final commit is an *ambiguous*
outcome: if PostgreSQL did not persist the transaction, the rollback and
release let the key retry; if PostgreSQL committed before the connection
failed, the mutation and finalized row are durable, the release fence keeps the
already-finalized row (its DELETE matches only a still-claimed row), and a
same-key retry replays the stored response without a second mutation. Both
cases return 503. An unexpected non-database commit exception rolls back and
releases, then propagates as a generic internal error. A handler exception or
a non-2xx result rolls back and releases the claim as well. The claim itself is
taken on a dedicated ledger pool and transaction, separate from the request
connection.

Logs never carry the key value or the request body: only the key length and
the error class.

Claim lease heartbeat: while the owned mutation runs, a background task
refreshes the claim lease every ``lease_seconds / 3`` (1-second floor) through
``PostgresIdempotencyLedger.heartbeat``. The update is fenced by the claim
version and ``state='claimed'``, so a stale owner whose claim was reclaimed
cannot extend the lease and stops heartbeating when it observes the lost claim.
The task is cancelled and awaited before render/finalize/release so it never
races a terminal ledger write, including when the request is cancelled while
waiting for that shutdown: the mutation is rolled back, the claim is released,
and the request's ``CancelledError`` propagates instead of being swallowed.

Remaining honest limit: the heartbeat shares the request's event loop, so a
synchronous event-loop block in a handler still stalls lease refresh. No
reconciliation/reaper worker exists yet, and there is still no request-level
lock/statement timeout.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from apierror_py import (
    INTERNAL_ERROR,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
    FieldError,
)
from apierror_py.codes import IDEMPOTENCY_IN_PROGRESS, IDEMPOTENCY_KEY_REUSE, NOT_FOUND
from fastapi import Depends, Header, Request, Response
from fastapi.encoders import jsonable_encoder
from ibex_idempotency import (
    IDEMPOTENCY_CONTRACT,
    KIND_CONFLICT,
    KIND_IN_PROGRESS,
    KIND_OWNED,
    KIND_REPLAY,
    CanonicalizationError,
    ClaimOutcome,
    ClaimToken,
    FinalizeSpec,
    LedgerError,
    PostgresIdempotencyLedger,
    fingerprint_request,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.client import ValidateResult
from app.authz import RequireOperatorAgentWrite, RequireOrgSettings
from app.deps import operator_org_session, org_session
from app.errors import ApiError
from app.ledger_metrics import observed_ledger
from app.services import agents as agent_service

logger = logging.getLogger(__name__)

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "X-Idempotency-Replayed"
MAX_IDEMPOTENCY_KEY_LENGTH = 256

_LEDGER_UNAVAILABLE_MSG = "Idempotency ledger unavailable"

Mutation = Callable[[], Awaitable[Any]]
AfterCommit = Callable[[], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class MutationOutcome:
    """Handler result plus callbacks that run only after a successful commit.

    A plain handler return value is also accepted and treated as a success with
    no post-commit callbacks.
    """

    result: Any
    after_commit: tuple[AfterCommit, ...] = ()


def parse_idempotency_key(raw: str | None) -> str | None:
    """Validate the optional header: blank is absent, oversize is a 400."""
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None
    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        message = (
            f"{IDEMPOTENCY_HEADER} must be at most "
            f"{MAX_IDEMPOTENCY_KEY_LENGTH} characters"
        )
        raise ApiError(
            code=VALIDATION_ERROR,
            message=message,
            field_errors=[
                FieldError(
                    field=f"header.{IDEMPOTENCY_HEADER}",
                    code="TOO_LONG",
                    message=message,
                )
            ],
        )
    return key


def get_idempotency_ledger(request: Request) -> PostgresIdempotencyLedger | None:
    """Return the ledger wired at startup, or ``None`` when the API has no database."""
    return getattr(request.app.state.api, "idempotency_ledger", None)


@dataclass(frozen=True, slots=True)
class IdempotencyGate:
    """Per-request claim context for one agent-scoped mutation.

    ``agent_id`` addresses the resource being mutated; it is not the caller's
    identity. The gate is inert when no ``Idempotency-Key`` was supplied.
    """

    request: Request
    token: ValidateResult
    session: AsyncSession
    agent_id: UUID
    key: str | None
    ledger: PostgresIdempotencyLedger | None

    async def execute(self, *, payload: Any, mutate: Mutation) -> Any:
        """Run ``mutate`` under the idempotency claim, or serve a stored replay.

        ``payload`` is the canonical JSON request payload used for the
        fingerprint (the PATCH body with unset fields excluded, ``{}`` for
        bodyless mutations). ``mutate`` performs the actual handler work.
        """
        if self.key is None:
            return await _run_unkeyed(self.session, mutate)
        key = self.key
        # Resolve the addressed agent under the caller's org *before* claiming:
        # the ledger FK sees only the agent id, so this is the check that keeps
        # a caller org from ever being paired with a foreign agent.
        soft_deleted_error = await self._resolve_target()
        ledger = self._require_ledger()
        outcome = await self._claim(ledger, key, self._request_hash(payload))
        if soft_deleted_error is not None:
            await _reject_fresh_claim_on_soft_deleted(ledger, outcome, soft_deleted_error)
        replay = _replay_response(outcome)
        if replay is not None:
            return replay
        _raise_claim_rejection(outcome)
        if outcome.kind != KIND_OWNED or outcome.claim is None:
            raise _ledger_unavailable()
        run = _RunContext(
            session=self.session,
            ledger=ledger,
            claim=outcome.claim,
            default_status=_route_status(self.request),
        )
        return await _run_owned(run, mutate)

    def _request_hash(self, payload: Any) -> str:
        try:
            return fingerprint_request(
                contract=IDEMPOTENCY_CONTRACT,
                method=self.request.method.upper(),
                path=_route_template(self.request),
                payload=payload,
            )
        except CanonicalizationError as exc:
            # The payload is outside the I-JSON/JCS domain (for example an
            # integer the double range cannot carry). Reject it as a request
            # error; never fall back to a different serialization.
            raise ApiError(
                code=VALIDATION_ERROR,
                message="Request body cannot be canonicalized",
            ) from exc

    def _require_ledger(self) -> PostgresIdempotencyLedger:
        if self.ledger is None:
            raise _ledger_unavailable()
        return self.ledger

    async def _resolve_target(self) -> ApiError | None:
        """404 unless the addressed agent exists in the caller's organization.

        ``get_agent`` is the management read and hides soft-deleted agents.
        A completed DELETE soft-deletes its target, so a retried DELETE would
        otherwise never reach the ledger that holds its stored 204. Only when
        the read says 404 does an org-scoped existence check (soft-deleted rows
        included) decide whether the claim may proceed; a foreign or absent
        agent still returns the existing 404 and no claim is attempted.

        Returns the 404 error when the agent is soft-deleted: a fresh claim
        must then be released and the 404 raised, while a replay is served.
        """
        try:
            await agent_service.get_agent(
                self.session, self.token.org_id, self.agent_id
            )
        except ApiError as exc:
            if exc.code != NOT_FOUND:
                raise
            if not await agent_service.agent_target_exists(
                self.session, self.token.org_id, self.agent_id
            ):
                raise
            return exc
        return None

    async def _claim(
        self, ledger: PostgresIdempotencyLedger, key: str, request_hash: str
    ) -> ClaimOutcome:
        try:
            return await observed_ledger(
                "claim",
                ledger.claim(
                    org_id=self.token.org_id,
                    agent_id=self.agent_id,
                    key=key,
                    request_hash=request_hash,
                ),
            )
        except LedgerError as exc:
            logger.warning(
                "idempotency claim failed error_class=%s key_length=%d org_id=%s",
                type(exc).__name__,
                len(key),
                self.token.org_id,
            )
            raise _ledger_unavailable() from exc


@dataclass(frozen=True, slots=True)
class IdempotencyTarget:
    """Verified caller session and addressed agent for one management mutation."""

    request: Request
    token: ValidateResult
    session: AsyncSession
    agent_id: UUID


def require_idempotency_target(
    request: Request,
    agent_id: UUID,
    token: RequireOrgSettings,
    session: Annotated[AsyncSession, Depends(org_session)],
) -> IdempotencyTarget:
    """Resolve the caller's org session and the addressed agent.

    ``RequireOrgSettings`` is the same gate the routes require, so an
    unauthorized caller is rejected with 403 during dependency resolution,
    before a handler could reach ``execute`` and create a claim.
    """
    return IdempotencyTarget(
        request=request, token=token, session=session, agent_id=agent_id
    )


def _build_gate(
    target: IdempotencyTarget | OperatorIdempotencyTarget,
    ledger: PostgresIdempotencyLedger | None,
    idempotency_key: str | None,
) -> IdempotencyGate:
    """Build the claim gate from the verified target and the optional header."""
    return IdempotencyGate(
        request=target.request,
        token=target.token,
        session=target.session,
        agent_id=target.agent_id,
        key=parse_idempotency_key(idempotency_key),
        ledger=ledger,
    )


def require_idempotency(
    target: Annotated[IdempotencyTarget, Depends(require_idempotency_target)],
    ledger: Annotated[
        PostgresIdempotencyLedger | None, Depends(get_idempotency_ledger)
    ],
    idempotency_key: Annotated[
        str | None, Header(alias=IDEMPOTENCY_HEADER)
    ] = None,
) -> IdempotencyGate:
    """Build the claim gate from a management bearer token target."""
    return _build_gate(target, ledger, idempotency_key)


Idempotency = Annotated[IdempotencyGate, Depends(require_idempotency)]


@dataclass(frozen=True, slots=True)
class OperatorIdempotencyTarget:
    """Verified operator session and addressed agent for one operator mutation."""

    request: Request
    token: ValidateResult
    session: AsyncSession
    agent_id: UUID


def require_operator_idempotency_target(
    request: Request,
    agent_id: UUID,
    operator: RequireOperatorAgentWrite,
    session: Annotated[AsyncSession, Depends(operator_org_session)],
) -> OperatorIdempotencyTarget:
    """Resolve the operator org session after the admin role and permission gate.

    ``RequireOperatorAgentWrite`` is a dependency of this target, so an
    unauthorized session is rejected before a handler can reach ``execute`` and
    create a ledger claim.
    """
    return OperatorIdempotencyTarget(
        request=request,
        token=ValidateResult(
            org_id=operator.org_id,
            permissions=operator.permissions,
            user_id=operator.subject,
            token_id=operator.session_id,
        ),
        session=session,
        agent_id=agent_id,
    )


def require_operator_idempotency(
    target: Annotated[
        OperatorIdempotencyTarget, Depends(require_operator_idempotency_target)
    ],
    ledger: Annotated[
        PostgresIdempotencyLedger | None, Depends(get_idempotency_ledger)
    ],
    idempotency_key: Annotated[
        str | None, Header(alias=IDEMPOTENCY_HEADER)
    ] = None,
) -> IdempotencyGate:
    """Build the claim gate from an operator session target."""
    return _build_gate(target, ledger, idempotency_key)


OperatorIdempotency = Annotated[
    IdempotencyGate, Depends(require_operator_idempotency)
]


def _ledger_unavailable() -> ApiError:
    return ApiError(code=SERVICE_DEGRADED, message=_LEDGER_UNAVAILABLE_MSG)


def _route_template(request: Request) -> str:
    """The server-assigned route template, never the caller's URL string."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not path:
        raise ApiError(code=INTERNAL_ERROR, message="Route template unavailable")
    return str(path)


def _route_status(request: Request) -> int:
    route = request.scope.get("route")
    return int(getattr(route, "status_code", None) or 200)


def _replay_response(outcome: ClaimOutcome) -> Response | None:
    """Serve the stored terminal response for a completed key."""
    if outcome.kind != KIND_REPLAY:
        return None
    status_code = outcome.status or 200
    headers = {REPLAYED_HEADER: "true"}
    if status_code == 204 or not outcome.response:
        return Response(status_code=status_code, headers=headers)
    return Response(
        content=outcome.response,
        status_code=status_code,
        media_type="application/json",
        headers=headers,
    )


def _raise_claim_rejection(outcome: ClaimOutcome) -> None:
    if outcome.kind == KIND_CONFLICT:
        raise ApiError(
            code=IDEMPOTENCY_KEY_REUSE,
            message="Idempotency key reused with a different request",
        )
    if outcome.kind == KIND_IN_PROGRESS:
        error = ApiError(
            code=IDEMPOTENCY_IN_PROGRESS,
            message="A request with this idempotency key is in progress",
        )
        if outcome.retry_after is not None:
            error.headers = (("Retry-After", str(outcome.retry_after)),)
        raise error


@dataclass(frozen=True, slots=True)
class _RunContext:
    session: AsyncSession
    ledger: PostgresIdempotencyLedger
    claim: ClaimToken
    default_status: int


async def _run_unkeyed(session: AsyncSession, mutate: Mutation) -> Any:
    """Run one unkeyed mutation: commit on success, roll back on failure."""
    try:
        outcome = _unwrap_outcome(await mutate())
    except BaseException:
        await _rollback_quietly(session)
        raise
    if _is_error_response(outcome.result):
        await _rollback_quietly(session)
        return outcome.result
    try:
        await session.commit()
    except BaseException:
        await _rollback_quietly(session)
        raise
    await _run_after_commit(outcome.after_commit)
    return outcome.result


async def _run_owned(run: _RunContext, mutate: Mutation) -> Any:
    """Execute the mutation and finalize it in one transaction before commit."""
    heartbeat = _start_heartbeat(run.ledger, run.claim)
    try:
        outcome = _unwrap_outcome(await mutate())
        await _stop_heartbeat(heartbeat)
    except BaseException:
        await _stop_heartbeat_quietly(heartbeat)
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        raise
    try:
        status_code, body = _render_result(outcome.result, run.default_status)
    except Exception:
        # The response cannot be stored; roll back and release so the key can
        # be retried rather than left 409 IN_PROGRESS until the lease expires.
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        raise
    if not 200 <= status_code < 300:
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        return outcome.result
    try:
        await observed_ledger(
            "finalize",
            run.ledger.finalize_in_transaction(
                run.session,
                run.claim,
                FinalizeSpec(status=status_code, response=body),
            ),
        )
    except LedgerError as exc:
        # Roll back the mutation with the failed finalize, then release the
        # claim so the same key can retry instead of reporting success.
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        logger.warning(
            "idempotency finalize failed error_class=%s org_id=%s",
            type(exc).__name__,
            run.claim.org_id,
        )
        raise _ledger_unavailable() from exc
    try:
        await run.session.commit()
    except (SQLAlchemyError, OSError) as exc:
        # A database/connection failure on the final commit is ambiguous: if
        # PostgreSQL did not persist the transaction, rolling back the
        # mutation and releasing the claim lets the same key retry; if
        # PostgreSQL committed before the connection error, the finalized row
        # is retained by the release fence and a same-key retry replays the
        # stored response (no second mutation). Either way report the
        # ledger-backed path as degraded (503) rather than a generic 500.
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        logger.warning(
            "idempotency commit failed error_class=%s org_id=%s",
            type(exc).__name__,
            run.claim.org_id,
        )
        raise _ledger_unavailable() from exc
    except BaseException:
        await _rollback_quietly(run.session)
        await _release_quietly(run.ledger, run.claim)
        raise
    await _run_after_commit(outcome.after_commit)
    return outcome.result


def _start_heartbeat(
    ledger: PostgresIdempotencyLedger, claim: ClaimToken
) -> asyncio.Task[None] | None:
    """Start the claim-lease heartbeat when the ledger supports it."""
    interval = getattr(ledger, "heartbeat_interval_seconds", 0.0)
    heartbeat = getattr(ledger, "heartbeat", None)
    if interval <= 0 or not callable(heartbeat):
        return None
    return asyncio.create_task(_heartbeat_loop(ledger, claim, float(interval)))


async def _cancel_and_drain_heartbeat(task: asyncio.Task[None]) -> None:
    """Cancel and await the heartbeat task before terminal ledger writes.

    The heartbeat's own cancellation is expected. If the request is cancelled
    while waiting, the heartbeat is still fully drained before the request's
    CancelledError is re-raised.
    """
    if not task.done():
        task.cancel()
    try:
        await asyncio.wait({task})
    except asyncio.CancelledError:
        with suppress(asyncio.CancelledError):
            await asyncio.wait({task})
        raise
    with suppress(asyncio.CancelledError):
        task.result()


async def _stop_heartbeat(task: asyncio.Task[None] | None) -> None:
    """Cancel and await the heartbeat before a terminal ledger write."""
    if task is None:
        return
    await _cancel_and_drain_heartbeat(task)


async def _stop_heartbeat_quietly(task: asyncio.Task[None] | None) -> None:
    """Best-effort heartbeat stop for failure-unwind paths."""
    if task is None or task.done():
        return
    with suppress(asyncio.CancelledError):
        await _cancel_and_drain_heartbeat(task)


async def _heartbeat_loop(
    ledger: PostgresIdempotencyLedger, claim: ClaimToken, interval: float
) -> None:
    """Refresh the claim lease until cancelled or the claim is lost."""
    while True:
        await asyncio.sleep(interval)
        try:
            owned = await observed_ledger("heartbeat", ledger.heartbeat(claim))
        except Exception as exc:  # noqa: BLE001 - heartbeat must not fail the mutation
            logger.warning(
                "idempotency heartbeat failed error_class=%s org_id=%s",
                type(exc).__name__,
                claim.org_id,
            )
            continue
        if owned is False:
            logger.warning(
                "idempotency claim lost during mutation org_id=%s", claim.org_id
            )
            return


def _unwrap_outcome(value: Any) -> MutationOutcome:
    if isinstance(value, MutationOutcome):
        return value
    return MutationOutcome(result=value)


def _is_error_response(result: Any) -> bool:
    return isinstance(result, Response) and not 200 <= result.status_code < 300


async def _rollback_quietly(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception as exc:  # noqa: BLE001 - cleanup must not mask the error
        logger.warning(
            "idempotency rollback failed error_class=%s", type(exc).__name__
        )


async def _run_after_commit(callbacks: tuple[AfterCommit, ...]) -> None:
    for callback in callbacks:
        try:
            await callback()
        except Exception as exc:  # noqa: BLE001 - post-commit work is best effort
            logger.warning(
                "idempotency post-commit callback failed error_class=%s",
                type(exc).__name__,
            )


async def _reject_fresh_claim_on_soft_deleted(
    ledger: PostgresIdempotencyLedger,
    outcome: ClaimOutcome,
    error: ApiError,
) -> None:
    """Serve a stored replay of a soft-deleted target; refuse a fresh claim.

    A fresh claim would make a concurrent same-key retry see 409 IN_PROGRESS
    instead of the handler's 404, so it is released and the 404 raised. Other
    outcomes (replay, in-progress, conflict) keep their own handling.
    """
    if outcome.kind != KIND_OWNED:
        return
    if outcome.claim is not None:
        await _release_quietly(ledger, outcome.claim)
    raise error


async def _release_quietly(
    ledger: PostgresIdempotencyLedger, claim: ClaimToken
) -> None:
    """Release a claim on a failed mutation; a release outage only expires the lease."""
    try:
        await observed_ledger("release", ledger.release(claim))
    except LedgerError as exc:
        logger.warning(
            "idempotency release failed error_class=%s org_id=%s",
            type(exc).__name__,
            claim.org_id,
        )


def _render_result(result: Any, default_status: int) -> tuple[int, bytes]:
    """Return the status and terminal body stored for a successful result."""
    if isinstance(result, Response):
        return result.status_code, bytes(result.body)
    content = jsonable_encoder(result)
    body = json.dumps(
        content,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return default_status, body


__all__ = [
    "IDEMPOTENCY_HEADER",
    "MAX_IDEMPOTENCY_KEY_LENGTH",
    "REPLAYED_HEADER",
    "Idempotency",
    "IdempotencyGate",
    "IdempotencyTarget",
    "MutationOutcome",
    "OperatorIdempotency",
    "OperatorIdempotencyTarget",
    "get_idempotency_ledger",
    "parse_idempotency_key",
    "require_idempotency",
    "require_operator_idempotency",
    "require_operator_idempotency_target",
]
