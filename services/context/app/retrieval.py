"""Parallel retrieval orchestration (milestone 3.5.C.2).

Three concurrent branches — not four
------------------------------------
The milestone MDX originally sketched a fourth ``history_task`` that would
read conversation text from the session-checkpoint store. That branch is
**not implemented** and must not be reintroduced:

1. ``AssembleContextRequest.recent_messages`` already carries history
   (packages/proto/.../context.proto) — zero I/O.
2. ``ibex_core.checkpoints`` stores ``messages_hash`` only, not message text
   (infra/migrations/postgres/000010_create_sessions.up.sql).
3. ``packages/session.Store`` exposes GetOrCreate / AppendCheckpoint /
   Complete / AbandonIdle — no history-read API.

``recent_messages`` are token-counted into ``history_tokens`` via
``BudgetCalculator`` (3.5.C.1). Cold search embeds **server-side** inside
``POST /v1/memories/search``; this orchestrator must not call the embedder
itself (would double-pay latency inside the ~45ms budget).

Forward mapping for 3.5.C.6 (gRPC AssembleContextResponse)
----------------------------------------------------------
- ``history_tokens`` → ``AssembleContextResponse.history_tokens``
- ``hot_memories`` + ``cold_memories`` → ``memories_used`` / ``memory_tokens``
- branch ``latency_ms`` → ``AssemblyMetrics`` fields
- ``sources_available`` → future sources_used / metrics flag
- ``directive.content`` → directive injection + ``directive_tokens``

Do not modify context.proto in this milestone.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from app.budget import BudgetCalculator, BudgetRequest, Message
from app.clients.directive import (
    DirectiveLookup,
    DirectiveLookupError,
    DirectivePayload,
    EmptyDirectiveLookup,
)
from app.clients.memory import (
    HotMemoriesRequest,
    MemoryCredentialUnavailable,
    MemoryHitPayload,
    MemoryHttpClient,
    MemoryHttpError,
    MemoryHttpForbidden,
    MemoryHttpTimeout,
    SearchMemoriesRequest,
)
from app.config import ContextSettings

logger = logging.getLogger(__name__)

BranchStatus = Literal["success", "timeout", "error"]
SourceName = Literal["directive", "hot", "cold"]

# Branch detail for a hit whose tenant disagrees with the verified principal.
MEMORY_TENANT_MISMATCH: str = "memory_tenant_mismatch"

# Branch detail for a memory read the memory service itself refused (HTTP 403):
# the org the assembly sent does not match the token's org, or the token lacks
# memory:read. Either way the branch produced no usable answer, and reporting it
# as an error is what turns silent under-retrieval into a visible one.
MEMORY_FORBIDDEN: str = "memory_forbidden"

# Branch detail for a retrieval call with no credential configured for the
# requested org/agent. Raised before any request is sent; never a generic error
# class name.
MEMORY_CREDENTIAL_UNAVAILABLE: str = "memory_credential_unavailable"


@dataclass(frozen=True, slots=True)
class BranchOutcome:
    status: BranchStatus
    latency_ms: float
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedDirective:
    content: str
    injection_mode: str
    version_id: str | None


@dataclass(frozen=True, slots=True)
class MemoryHit:
    memory_id: str
    org_id: str
    agent_id: str
    content: str
    category: str
    confidence: float
    similarity: float
    rank: int
    source: str
    conflict_groups: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    org_id: UUID
    agent_id: UUID
    query: str
    model: str
    recent_messages: Sequence[Message]
    hot_limit: int = 20
    cold_limit: int = 10
    min_confidence: float = 0.0


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    directive: ResolvedDirective | None
    directive_outcome: BranchOutcome
    hot_memories: list[MemoryHit]
    hot_outcome: BranchOutcome
    cold_memories: list[MemoryHit]
    cold_outcome: BranchOutcome
    recent_messages: list[Message]
    history_tokens: int
    sources_available: frozenset[str]


@dataclass(frozen=True, slots=True)
class _BranchResult:
    name: SourceName
    outcome: BranchOutcome
    directive: ResolvedDirective | None = None
    memories: tuple[MemoryHit, ...] = ()


class ParallelRetriever:
    """Fan out directive + hot + cold under per-branch and outer timeouts."""

    def __init__(
        self,
        *,
        settings: ContextSettings,
        memory: MemoryHttpClient,
        directive: DirectiveLookup | None = None,
        budget: BudgetCalculator | None = None,
    ) -> None:
        self._settings = settings
        self._memory = memory
        self._directive: DirectiveLookup = directive or EmptyDirectiveLookup()
        self._budget = budget or BudgetCalculator()

    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        messages = list(request.recent_messages)
        # Count history before I/O so a total outer timeout still yields tokens.
        history_tokens = self._budget.calculate(
            BudgetRequest(model=request.model, messages=messages, directive=""),
        ).messages_tokens

        branch_results = await self._gather_branches(request)
        return _merge_results(branch_results, messages=messages, history_tokens=history_tokens)

    async def _gather_branches(
        self,
        request: RetrievalRequest,
    ) -> tuple[_BranchResult, _BranchResult, _BranchResult]:
        """Run three branches; on outer deadline keep finished work, cancel the rest."""
        named = (
            ("directive", asyncio.create_task(self._directive_branch(request))),
            ("hot", asyncio.create_task(self._hot_branch(request))),
            ("cold", asyncio.create_task(self._cold_branch(request))),
        )
        tasks = {task: name for name, task in named}
        done = await _wait_with_cancel(
            set(tasks.keys()),
            self._settings.retrieval_wall_ms / 1000.0,
        )
        wall_ms = self._settings.retrieval_wall_ms
        results = {
            name: _result_for_task(name, task, done, wall_ms)
            for task, name in tasks.items()
        }
        return (results["directive"], results["hot"], results["cold"])

    async def _directive_branch(self, request: RetrievalRequest) -> _BranchResult:
        timeout_s = self._settings.directive_timeout_ms / 1000.0
        started = time.perf_counter()
        try:
            payload = await asyncio.wait_for(
                self._directive.lookup(request.org_id, request.agent_id),
                timeout=timeout_s,
            )
        except TimeoutError:
            return _BranchResult(
                name="directive",
                outcome=BranchOutcome(
                    "timeout",
                    (time.perf_counter() - started) * 1000.0,
                    "directive_timeout",
                ),
            )
        except DirectiveLookupError as exc:
            return _BranchResult(
                name="directive",
                outcome=BranchOutcome(
                    "error",
                    (time.perf_counter() - started) * 1000.0,
                    str(exc),
                ),
            )
        except Exception as exc:  # noqa: BLE001 — fail-open
            return _BranchResult(
                name="directive",
                outcome=BranchOutcome(
                    "error",
                    (time.perf_counter() - started) * 1000.0,
                    type(exc).__name__,
                ),
            )
        elapsed = (time.perf_counter() - started) * 1000.0
        resolved = _directive_from_payload(payload)
        # Empty content is a successful lookup (agent has no directive).
        return _BranchResult(
            name="directive",
            outcome=BranchOutcome("success", elapsed),
            directive=resolved if resolved.content else None,
        )

    async def _hot_branch(self, request: RetrievalRequest) -> _BranchResult:
        return await self._memory_source_branch("hot", request)

    async def _cold_branch(self, request: RetrievalRequest) -> _BranchResult:
        return await self._memory_source_branch("cold", request)

    async def _memory_source_branch(
        self,
        name: SourceName,
        request: RetrievalRequest,
    ) -> _BranchResult:
        timeout_ms = (
            self._settings.hot_timeout_ms if name == "hot" else self._settings.cold_timeout_ms
        )
        return await self._memory_branch(
            name=name,
            request=request,
            timeout_ms=timeout_ms,
            fetch=lambda timeout_s: self._fetch_memories(name, request, timeout_s),
        )

    def _fetch_memories(
        self,
        name: SourceName,
        request: RetrievalRequest,
        timeout_s: float,
    ):
        if name == "hot":
            return self._memory.get_hot_memories(
                HotMemoriesRequest(
                    org_id=request.org_id,
                    agent_id=request.agent_id,
                    timeout_seconds=timeout_s,
                    limit=request.hot_limit,
                    min_confidence=request.min_confidence,
                )
            )
        return self._memory.search_memories(
            SearchMemoriesRequest(
                org_id=request.org_id,
                agent_id=request.agent_id,
                query=request.query,
                timeout_seconds=timeout_s,
                limit=request.cold_limit,
                min_confidence=request.min_confidence,
            )
        )

    async def _memory_branch(
        self,
        *,
        name: SourceName,
        request: RetrievalRequest,
        timeout_ms: float,
        fetch,
    ) -> _BranchResult:
        """Fetch one source's memories within its own deadline.

        Every outcome is a ``_BranchResult``: a timeout, a transport error and a
        cancelled sibling all become a non-raising result, because context
        assembly is fail-open (ADR-0071, ADR-0096). The caller merges whatever
        arrived.
        """
        timeout_s = timeout_ms / 1000.0
        started = time.perf_counter()
        try:
            hits = await asyncio.wait_for(fetch(timeout_s), timeout=timeout_s)
        except TimeoutError:
            return _timeout_memories(name, started, f"{name}_timeout")
        except MemoryHttpError as exc:
            # One handler for the whole memory HTTP path, dispatched by type.
            # ``MemoryHttpTimeout`` and ``MemoryHttpForbidden`` are siblings:
            # both derive directly from ``MemoryHttpError`` and neither derives
            # from the other, so the order of the checks below cannot shadow an
            # outcome.
            if isinstance(exc, MemoryCredentialUnavailable):
                # Log the branch and source label only: no org id, agent id,
                # token, or memory content. The response detail keeps the
                # specific ``memory_credential_unavailable`` reason.
                logger.warning("context_memory_unavailable source=%s reason=unresolved_token", name)
                return _error_memories(name, started, MEMORY_CREDENTIAL_UNAVAILABLE)
            if isinstance(exc, MemoryHttpForbidden):
                # Memory refused the call for this org: the assembly would
                # otherwise look successful with zero hits, which is the
                # under-retrieval this detail exists to expose. Log the branch
                # and status only — no org id, no token, no content.
                logger.warning(
                    "context_memory_forbidden source=%s status=%s",
                    name,
                    exc.status_code,
                )
                return _error_memories(name, started, MEMORY_FORBIDDEN)
            # A memory HTTP timeout carries no status code but is still a timeout
            # outcome, not an error, so it keeps its own detail and its own shape.
            if isinstance(exc, MemoryHttpTimeout):
                return _timeout_memories(name, started, f"{name}_http_timeout")
            return _error_memories(name, started, str(exc))
        except Exception as exc:  # noqa: BLE001 — fail-open
            return _error_memories(name, started, type(exc).__name__)
        return _success_memories(name, started, hits, request)


def _directive_from_payload(payload: DirectivePayload) -> ResolvedDirective:
    return ResolvedDirective(
        content=payload.content,
        injection_mode=payload.injection_mode,
        version_id=payload.version_id,
    )


def _hit_from_payload(payload: MemoryHitPayload) -> MemoryHit:
    return MemoryHit(
        memory_id=payload.memory_id,
        org_id=payload.org_id,
        agent_id=payload.agent_id,
        content=payload.content,
        category=payload.category,
        confidence=payload.confidence,
        similarity=payload.similarity,
        rank=payload.rank,
        source=payload.source,
        conflict_groups=payload.conflict_groups,
    )


def _success_memories(
    name: SourceName,
    started: float,
    hits: list[MemoryHitPayload],
    request: RetrievalRequest,
) -> _BranchResult:
    """Accept a branch only when every hit belongs to the requesting principal.

    ADR-0096 H2: memory content is injected into a model prompt, so a hit from
    another tenant is a cross-tenant injection path even when the memory
    service answered the call. One foreign hit fails the whole branch; nothing
    from it is packed. Content is never logged.
    """
    foreign = _foreign_hit(hits, request)
    if foreign is not None:
        logger.warning(
            "context_memory_tenant_mismatch source=%s memory_id=%s",
            name,
            foreign.memory_id,
        )
        return _error_memories(name, started, MEMORY_TENANT_MISMATCH)
    return _BranchResult(
        name=name,
        outcome=BranchOutcome("success", (time.perf_counter() - started) * 1000.0),
        memories=tuple(_hit_from_payload(h) for h in hits),
    )


def _foreign_hit(
    hits: Sequence[MemoryHitPayload],
    request: RetrievalRequest,
) -> MemoryHitPayload | None:
    expected_org = str(request.org_id)
    expected_agent = str(request.agent_id)
    for hit in hits:
        if hit.org_id != expected_org or hit.agent_id != expected_agent:
            return hit
    return None


def _timeout_memories(name: SourceName, started: float, detail: str) -> _BranchResult:
    return _BranchResult(
        name=name,
        outcome=BranchOutcome("timeout", (time.perf_counter() - started) * 1000.0, detail),
    )


def _error_memories(name: SourceName, started: float, detail: str) -> _BranchResult:
    return _BranchResult(
        name=name,
        outcome=BranchOutcome("error", (time.perf_counter() - started) * 1000.0, detail),
    )


async def _wait_with_cancel(
    task_set: set[asyncio.Task[Any]],
    timeout_s: float,
) -> set[asyncio.Task[Any]]:
    done: set[asyncio.Task[Any]] = set()
    try:
        done, _pending = await asyncio.wait(task_set, timeout=timeout_s)
    finally:
        unfinished = [task for task in task_set if not task.done()]
        for task in unfinished:
            task.cancel()
        if unfinished:
            await asyncio.gather(*unfinished, return_exceptions=True)
    return done


def _result_for_task(
    name: SourceName,
    task: asyncio.Task[Any],
    done: set[asyncio.Task[Any]],
    outer_timeout_ms: float,
) -> _BranchResult:
    if task in done and not task.cancelled():
        try:
            return _coerce_branch(name, task.result())
        except Exception as exc:  # noqa: BLE001
            return _BranchResult(
                name=name,
                outcome=BranchOutcome("error", 0.0, type(exc).__name__),
            )
    return _BranchResult(
        name=name,
        outcome=BranchOutcome("timeout", outer_timeout_ms, "outer_deadline"),
    )


def _coerce_branch(name: SourceName, value: object) -> _BranchResult:
    if isinstance(value, _BranchResult):
        return value
    if isinstance(value, BaseException):
        return _BranchResult(
            name=name,
            outcome=BranchOutcome("error", 0.0, type(value).__name__),
        )
    return _BranchResult(
        name=name,
        outcome=BranchOutcome("error", 0.0, "unexpected_branch_result"),
    )


def _merge_results(
    branches: tuple[_BranchResult, _BranchResult, _BranchResult],
    *,
    messages: list[Message],
    history_tokens: int,
) -> RetrievalResult:
    by_name = {b.name: b for b in branches}
    directive_b = by_name["directive"]
    hot_b = by_name["hot"]
    cold_b = by_name["cold"]
    sources: set[str] = set()
    if directive_b.outcome.status == "success":
        sources.add("directive")
    if hot_b.outcome.status == "success":
        sources.add("hot")
    if cold_b.outcome.status == "success":
        sources.add("cold")
    return RetrievalResult(
        directive=directive_b.directive,
        directive_outcome=directive_b.outcome,
        hot_memories=list(hot_b.memories),
        hot_outcome=hot_b.outcome,
        cold_memories=list(cold_b.memories),
        cold_outcome=cold_b.outcome,
        recent_messages=messages,
        history_tokens=history_tokens,
        sources_available=frozenset(sources),
    )
