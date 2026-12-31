"""ADR-0104 idempotency expiry/reconciliation worker core.

The worker claims a bounded batch of due reconciliation rows through a
least-privilege capability role, resolves each row's ``operation_scope`` through
a fixed hook registry, and applies the resulting decision through a fresh
capability-role transaction. Hooks are only registered for operations whose
effect can be proven absent under an atomic transaction; there is no generic
reconcile-anything hook.

Logs and metrics never include idempotency keys, request hashes, response
content, or other claim payload.
"""

from __future__ import annotations

import inspect
import logging
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_idempotency_reconcile

logger = logging.getLogger(__name__)

RECONCILE_BATCH_LIMIT = 10
RECONCILE_LEASE_SECONDS = 60.0
RECONCILE_MAX_ATTEMPTS = 5
RECONCILE_TASK_SOFT_TIME_LIMIT_SECONDS = 120
RECONCILE_BACKOFF_BASE_SECONDS = 30.0
RECONCILE_BACKOFF_CAP_SECONDS = 3600.0
RECONCILE_JITTER_FRACTION = 0.25
_MAX_BACKOFF_EXPONENT = 8
_MAX_ERROR_CHARS = 256
_MAX_REASON_CHARS = 128

OUTCOME_LABELS: tuple[str, ...] = (
    "claimed",
    "released",
    "held",
    "retried",
    "terminal",
    "finalized",
    "stale",
    "error",
    "skipped",
)

DECISION_RELEASE = "release"
DECISION_RETRY = "retry"
DECISION_TERMINAL = "terminal"
DECISION_FINALIZED = "finalized"

RECONCILE_OUTCOME_COUNTER = Counter(
    "ibex_worker_idempotency_reconcile_total",
    "Idempotency reconciliation outcomes",
    ["outcome"],
)

_CLAIM_SQL = (
    "SELECT id, organization_id, agent_id, dedupe_key, request_hash, "
    "operation_scope, version, reconcile_attempts "
    "FROM ibex_core.idempotency_reconcile_claim("
    "CAST(:operations AS text[]), :limit, :lease_seconds, :max_attempts)"
)
_RELEASE_SQL = (
    "SELECT ibex_core.idempotency_reconcile_release(:id, :org_id, :version)"
)
_RETRY_SQL = (
    "SELECT ibex_core.idempotency_reconcile_retry("
    ":id, :org_id, :version, :next_attempt, :error)"
)
_TERMINAL_SQL = (
    "SELECT ibex_core.idempotency_reconcile_fail_terminal("
    ":id, :org_id, :version, :reason, :error)"
)
_FINALIZE_SQL = (
    "SELECT ibex_core.idempotency_reconcile_finalize("
    ":id, :org_id, :version, :status, :response)"
)


@dataclass(frozen=True, slots=True)
class ReconcileCandidate:
    """One claimed ledger row eligible for reconciliation."""

    id: UUID
    organization_id: UUID
    agent_id: UUID
    dedupe_key: str
    request_hash: str
    operation_scope: str | None
    version: int
    reconcile_attempts: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> ReconcileCandidate:
        scope = row["operation_scope"]
        return cls(
            id=UUID(str(row["id"])),
            organization_id=UUID(str(row["organization_id"])),
            agent_id=UUID(str(row["agent_id"])),
            dedupe_key=str(row["dedupe_key"]),
            request_hash=str(row["request_hash"]),
            operation_scope=None if scope is None else str(scope),
            version=int(row["version"]),
            reconcile_attempts=int(row["reconcile_attempts"]),
        )

    def fence_params(self) -> dict[str, object]:
        return {
            "id": self.id,
            "org_id": self.organization_id,
            "version": self.version,
        }


@dataclass(frozen=True, slots=True)
class ReconcileDecision:
    """What the worker should do with one candidate after its hook runs."""

    kind: str
    next_attempt: datetime | None = None
    error: str | None = None
    reason: str | None = None
    status: int | None = None
    response: bytes | None = None

    @classmethod
    def release(cls) -> ReconcileDecision:
        return cls(kind=DECISION_RELEASE)

    @classmethod
    def retry(
        cls,
        *,
        next_attempt: datetime | None = None,
        error: str | None = None,
        reason: str | None = None,
    ) -> ReconcileDecision:
        return cls(
            kind=DECISION_RETRY,
            next_attempt=next_attempt,
            error=error,
            reason=reason,
        )

    @classmethod
    def terminal(
        cls, *, reason: str, error: str | None = None
    ) -> ReconcileDecision:
        return cls(kind=DECISION_TERMINAL, reason=reason, error=error)

    @classmethod
    def finalized(cls, *, status: int, response: bytes) -> ReconcileDecision:
        return cls(kind=DECISION_FINALIZED, status=status, response=response)


class ReconcileHook(Protocol):
    """Async-or-sync hook returning the decision for one claimed candidate."""

    def __call__(
        self, candidate: ReconcileCandidate
    ) -> ReconcileDecision | Awaitable[ReconcileDecision]: ...


@dataclass(frozen=True, slots=True)
class ReconcileConfig:
    """Options controlling one bounded reconciliation batch."""

    hooks: Mapping[str, ReconcileHook] | None = None
    limit: int = RECONCILE_BATCH_LIMIT
    lease_seconds: float = RECONCILE_LEASE_SECONDS
    max_attempts: int = RECONCILE_MAX_ATTEMPTS
    now: datetime | None = None
    jitter: float | Callable[[], float] = random.random


@dataclass(slots=True)
class ReconcileReport:
    """Bounded reconciliation outcome counts (also the metric labels)."""

    claimed: int = 0
    released: int = 0
    held: int = 0
    retried: int = 0
    terminal: int = 0
    finalized: int = 0
    stale: int = 0
    error: int = 0
    skipped: int = 0

    def as_dict(self) -> dict[str, int]:
        return {label: int(getattr(self, label)) for label in OUTCOME_LABELS}


@dataclass(frozen=True, slots=True)
class _ReconcileContext:
    session_factory: async_sessionmaker[AsyncSession]
    hooks: Mapping[str, ReconcileHook]
    max_attempts: int
    now: datetime
    jitter: float


def zero_counts() -> dict[str, int]:
    """Return a zeroed outcome-count mapping with the bounded metric labels."""
    return ReconcileReport().as_dict()


def retry_delay(attempts: int, jitter: float = 0.0) -> float:
    """Deterministic exponential backoff with bounded jitter, capped at 1h.

    ``attempts`` is clamped to at least 1 (and the exponent is bounded so a
    large attempt count cannot overflow before the cap applies). ``jitter`` is
    a fraction in ``[0, 1]``; it adds up to ``RECONCILE_JITTER_FRACTION`` of the
    base delay, and the final value never exceeds the cap.
    """
    exponent = min(max(int(attempts), 1) - 1, _MAX_BACKOFF_EXPONENT)
    base = min(
        RECONCILE_BACKOFF_CAP_SECONDS,
        RECONCILE_BACKOFF_BASE_SECONDS * (2**exponent),
    )
    fraction = max(0.0, min(1.0, float(jitter)))
    delay = base * (1.0 + RECONCILE_JITTER_FRACTION * fraction)
    return min(RECONCILE_BACKOFF_CAP_SECONDS, delay)


def _release_hook(candidate: ReconcileCandidate) -> ReconcileDecision:
    del candidate
    return ReconcileDecision.release()


# Fixed registry keyed by the server-assigned operation_scope. Only operations
# whose effect is proven absent under an atomic transaction are registered.
# ``worker.extraction.enqueue`` is registered now that ADR-0105 slice 2 commits
# the durable outbox insert and ledger finalize in one transaction, so a
# reconciling/expired claim proves no outbox row committed. ``chat.completion``
# and ``session.terminate`` remain uncertain-effect operations and stay out of
# automatic reconciliation (ADR-0104 §4).
DEFAULT_RECONCILE_HOOKS: dict[str, ReconcileHook] = {
    "memory.create": _release_hook,
    "management.agent.mutation": _release_hook,
    "worker.extraction.enqueue": _release_hook,
}


def _truncate(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return str(value)[:limit]


def _sample_jitter(jitter: float | Callable[[], float]) -> float:
    value = jitter() if callable(jitter) else jitter
    return max(0.0, min(1.0, float(value)))


async def _claim_candidates(
    ctx: _ReconcileContext, *, limit: int, lease_seconds: float
) -> list[ReconcileCandidate]:
    async with session_as_idempotency_reconcile(ctx.session_factory) as session:
        result = await session.execute(
            text(_CLAIM_SQL),
            {
                "operations": sorted(ctx.hooks),
                "limit": int(limit),
                "lease_seconds": float(lease_seconds),
                "max_attempts": int(ctx.max_attempts),
            },
        )
        return [ReconcileCandidate.from_row(row) for row in result.mappings().all()]


async def _execute_scalar(
    session_factory: async_sessionmaker[AsyncSession],
    statement: str,
    params: Mapping[str, object],
) -> Any:
    async with session_as_idempotency_reconcile(session_factory) as session:
        result = await session.execute(text(statement), dict(params))
        return result.scalar_one()


async def _apply_release(
    ctx: _ReconcileContext, candidate: ReconcileCandidate
) -> str:
    outcome = str(
        await _execute_scalar(
            ctx.session_factory, _RELEASE_SQL, candidate.fence_params()
        )
    )
    if outcome == "deleted":
        return "released"
    if outcome == "held":
        return "held"
    return "stale"


async def _apply_retry(
    ctx: _ReconcileContext,
    candidate: ReconcileCandidate,
    decision: ReconcileDecision,
) -> str:
    delay = retry_delay(candidate.reconcile_attempts, ctx.jitter)
    next_attempt = decision.next_attempt or (ctx.now + timedelta(seconds=delay))
    error = _truncate(decision.error or decision.reason or "retry", _MAX_ERROR_CHARS)
    params = candidate.fence_params() | {
        "next_attempt": next_attempt,
        "error": error,
    }
    applied = bool(
        await _execute_scalar(ctx.session_factory, _RETRY_SQL, params)
    )
    return "retried" if applied else "stale"


async def _apply_terminal(
    ctx: _ReconcileContext,
    candidate: ReconcileCandidate,
    reason: str,
    error: str | None,
) -> str:
    params = candidate.fence_params() | {
        "reason": _truncate(reason, _MAX_REASON_CHARS) or "terminal",
        "error": _truncate(error or reason, _MAX_ERROR_CHARS),
    }
    applied = bool(
        await _execute_scalar(ctx.session_factory, _TERMINAL_SQL, params)
    )
    return "terminal" if applied else "stale"


async def _apply_finalized(
    ctx: _ReconcileContext,
    candidate: ReconcileCandidate,
    decision: ReconcileDecision,
) -> str:
    if decision.status is None or decision.response is None:
        return await _apply_terminal(
            ctx, candidate, "invalid_finalize", "missing_payload"
        )
    params = candidate.fence_params() | {
        "status": int(decision.status),
        "response": bytes(decision.response),
    }
    applied = bool(
        await _execute_scalar(ctx.session_factory, _FINALIZE_SQL, params)
    )
    return "finalized" if applied else "stale"


async def _invoke_hook(
    hook: ReconcileHook, candidate: ReconcileCandidate
) -> ReconcileDecision:
    try:
        decision = hook(candidate)
        if inspect.isawaitable(decision):
            decision = await decision
    except Exception as exc:  # noqa: BLE001 - hook failure becomes a bounded retry
        error_type = type(exc).__name__
        logger.warning(
            "idempotency_reconcile_hook_error operation=%s error_type=%s",
            candidate.operation_scope or "-",
            error_type,
        )
        return ReconcileDecision.retry(reason="hook_error", error=error_type)
    if not isinstance(decision, ReconcileDecision):
        return ReconcileDecision.terminal(
            reason="invalid_hook_result",
            error=type(decision).__name__,
        )
    return decision


async def _decision_for(
    ctx: _ReconcileContext, candidate: ReconcileCandidate
) -> ReconcileDecision:
    if candidate.reconcile_attempts > ctx.max_attempts:
        return ReconcileDecision.terminal(
            reason="attempts_exhausted", error="attempts_exhausted"
        )
    hook = ctx.hooks.get(candidate.operation_scope or "")
    if hook is None:
        # Claim was asked for registered scopes only; an unexpected scope is
        # failed closed instead of retried indefinitely.
        return ReconcileDecision.terminal(reason="no_hook", error="no_hook")
    return await _invoke_hook(hook, candidate)


async def _apply_decision(
    ctx: _ReconcileContext,
    candidate: ReconcileCandidate,
    decision: ReconcileDecision,
) -> str:
    if decision.kind == DECISION_RELEASE:
        return await _apply_release(ctx, candidate)
    if decision.kind == DECISION_RETRY:
        return await _apply_retry(ctx, candidate, decision)
    if decision.kind == DECISION_TERMINAL:
        return await _apply_terminal(
            ctx,
            candidate,
            decision.reason or "terminal",
            decision.error or decision.reason,
        )
    if decision.kind == DECISION_FINALIZED:
        return await _apply_finalized(ctx, candidate, decision)
    return await _apply_terminal(
        ctx, candidate, "unsupported_decision", decision.kind
    )


async def _reconcile_candidate(
    ctx: _ReconcileContext, candidate: ReconcileCandidate
) -> str:
    decision = await _decision_for(ctx, candidate)
    try:
        return await _apply_decision(ctx, candidate, decision)
    except Exception as exc:  # noqa: BLE001 - per-row failure is isolated
        logger.warning(
            "idempotency_reconcile_apply_error operation=%s error_type=%s",
            candidate.operation_scope or "-",
            type(exc).__name__,
        )
        return "error"


def _record_report(report: ReconcileReport) -> None:
    counts = report.as_dict()
    for label, count in counts.items():
        if count:
            RECONCILE_OUTCOME_COUNTER.labels(outcome=label).inc(count)
    summary = " ".join(f"{label}={count}" for label, count in counts.items() if count)
    if report.error:
        logger.warning("idempotency_reconcile_completed %s", summary or "no_outcomes")
    else:
        logger.info("idempotency_reconcile_completed %s", summary or "no_outcomes")


async def run_reconcile_batch(
    session_factory: async_sessionmaker[AsyncSession],
    options: ReconcileConfig | None = None,
) -> dict[str, int]:
    """Claim and settle one bounded batch of due reconciliation rows."""
    config = ReconcileConfig() if options is None else options
    registry = (
        DEFAULT_RECONCILE_HOOKS if config.hooks is None else dict(config.hooks)
    )
    report = ReconcileReport()
    if not registry:
        report.skipped = 1
        _record_report(report)
        return report.as_dict()
    ctx = _ReconcileContext(
        session_factory=session_factory,
        hooks=registry,
        max_attempts=int(config.max_attempts),
        now=config.now or datetime.now(UTC),
        jitter=_sample_jitter(config.jitter),
    )
    candidates = await _claim_candidates(
        ctx, limit=config.limit, lease_seconds=config.lease_seconds
    )
    report.claimed = len(candidates)
    for candidate in candidates:
        outcome = await _reconcile_candidate(ctx, candidate)
        setattr(report, outcome, getattr(report, outcome) + 1)
    _record_report(report)
    return report.as_dict()
