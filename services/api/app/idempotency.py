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

Only a successful (2xx) handler result is finalized for replay. A handler
exception or a non-2xx result releases the claim so the operation can be
retried; if finalization fails after the mutation committed, the request fails
closed with 503 rather than reporting a success that cannot be replayed.

Logs never carry the key value or the request body: only the key length and
the error class.

Known hardening residual: the claim lease is not heartbeated. A mutation that
blocks longer than the 120-second lease (for example on the agent row lock) can
be reclaimed and run concurrently; the stale owner then fails its finalize and
the caller sees 503 after a committed mutation. Single-agent mutations are
short, but a request-level lock/statement timeout is still open.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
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
    LedgerError,
    PostgresIdempotencyLedger,
    fingerprint_request,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.client import ValidateResult
from app.authz import RequireOrgSettings
from app.deps import org_session
from app.errors import ApiError
from app.ledger_metrics import observed_ledger
from app.services import agents as agent_service

logger = logging.getLogger(__name__)

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "X-Idempotency-Replayed"
MAX_IDEMPOTENCY_KEY_LENGTH = 256

_LEDGER_UNAVAILABLE_MSG = "Idempotency ledger unavailable"

Mutation = Callable[[], Awaitable[Any]]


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
            return await mutate()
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
        return await _run_owned(ledger, outcome.claim, mutate, _route_status(self.request))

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


def require_idempotency(
    target: Annotated[IdempotencyTarget, Depends(require_idempotency_target)],
    ledger: Annotated[
        PostgresIdempotencyLedger | None, Depends(get_idempotency_ledger)
    ],
    idempotency_key: Annotated[
        str | None, Header(alias=IDEMPOTENCY_HEADER)
    ] = None,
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


Idempotency = Annotated[IdempotencyGate, Depends(require_idempotency)]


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


async def _run_owned(
    ledger: PostgresIdempotencyLedger,
    claim: ClaimToken,
    mutate: Mutation,
    default_status: int,
) -> Any:
    """Execute the mutation, then finalize (2xx) or release (anything else)."""
    try:
        result = await mutate()
    except BaseException:
        await _release_quietly(ledger, claim)
        raise
    try:
        status_code, body = _render_result(result, default_status)
    except Exception:
        # The mutation committed but its response cannot be stored; leaving the
        # claim would only produce 409 IN_PROGRESS until the lease expires.
        await _release_quietly(ledger, claim)
        raise
    if not 200 <= status_code < 300:
        await _release_quietly(ledger, claim)
        return result
    try:
        await observed_ledger(
            "finalize",
            ledger.finalize(claim, status=status_code, response=body),
        )
    except LedgerError as exc:
        # The mutation is already committed. Returning the success would leave
        # a claim that can neither be replayed nor retried, so fail closed.
        logger.warning(
            "idempotency finalize failed after the mutation committed "
            "error_class=%s org_id=%s",
            type(exc).__name__,
            claim.org_id,
        )
        raise _ledger_unavailable() from exc
    return result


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
    "get_idempotency_ledger",
    "parse_idempotency_key",
    "require_idempotency",
]
