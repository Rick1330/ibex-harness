"""AssembleContext orchestration (milestone 3.5.C.6 / ADR-0071).

Wires retrieve → budget → score → pack → format with L0–L2 degradation
classification from ``BranchOutcome``. Does not own the gRPC transport — see
``app.server``. L3 (proxy fail-open on DEADLINE_EXCEEDED) is outside this module.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, cast
from uuid import UUID

from app.budget import (
    MIN_VIABLE_MEMORY_BUDGET,
    BudgetCalculator,
    BudgetRequest,
    Message,
    TokenBudget,
    WrappedMemoryEstimate,
    estimate_wrapped_memory_tokens,
    representative_nonce,
)
from app.capability_catalog import CapabilityCatalog, TokenizerFamilyPolicy, default_catalog
from app.config import ContextSettings
from app.estimate import estimate_tokens
from app.formatter import ContextFormatter, FormatRequest, FormattedContext
from app.packer import BUCKET_SIZE, ContextPacker, PackedMemories, ScoredMemory
from app.pipeline import score_retrieval_hits
from app.retrieval import ParallelRetriever, RetrievalRequest, RetrievalResult

logger = logging.getLogger(__name__)

DegradationLevel = Literal["L0", "L1", "L2"]


@dataclass(frozen=True, slots=True)
class AssemblyOptions:
    """In-process options mirroring proto AssemblyOptions (subset used by C.6)."""

    skip_cold_memories: bool = False
    skip_hot_memories: bool = False
    max_memories: int = 0


@dataclass(frozen=True, slots=True)
class AssemblyMetricsSnapshot:
    """Stage timings mapped to proto AssemblyMetrics field names."""

    budget_calculation_ms: int
    directive_load_ms: int
    hot_memory_retrieval_ms: int
    cold_memory_retrieval_ms: int
    ranking_ms: int
    packing_ms: int
    formatting_ms: int
    total_ms: int
    candidates_evaluated: int


@dataclass(frozen=True, slots=True)
class MemoryUsedRecord:
    """Packed memory metadata for AssembleContextResponse.memories_used."""

    memory_id: str
    composite_score: float
    relevance_score: float
    recency_score: float
    usefulness_score: float
    rank: int
    category: str
    exclusion: str = "included"
    similarity: float = 0.0
    confidence: float = 0.0
    token_estimate: int = 0


@dataclass(frozen=True, slots=True)
class AssemblyResult:
    """Domain result of one AssembleContext orchestration."""

    formatted: FormattedContext
    packed: PackedMemories
    budget: TokenBudget
    retrieval: RetrievalResult
    metrics: AssemblyMetricsSnapshot
    degradation_level: DegradationLevel
    memories_used: tuple[MemoryUsedRecord, ...]
    tokens_used: int
    request_id: str = ""
    trace_id: str = ""
    span_id: str = ""
    score_schema: str = "interim_v1"


@dataclass(frozen=True, slots=True)
class AssembleRequest:
    """Domain inputs for ``assemble_context`` (avoids proto dependency)."""

    org_id: UUID
    agent_id: UUID
    query: str
    model: str
    recent_messages: Sequence[Message]
    session_id: str = ""
    directive_version_id: str = ""
    request_id: str = ""
    trace_id: str = ""
    span_id: str = ""
    # When > 0, caps TokenBudget.usable_budget (proto available_tokens).
    available_tokens: int = 0
    options: AssemblyOptions = AssemblyOptions()
    tool_schemas: Sequence[str] = ()
    authz_snapshot_id: str = ""
    authz_snapshot_digest: str = ""
    policy_epoch: int = 0


@dataclass(frozen=True, slots=True)
class _AssemblerDeps:
    """Optional injectable collaborators for ``ContextAssembler``."""

    formatter: ContextFormatter | None = None
    budget: BudgetCalculator | None = None
    catalog: CapabilityCatalog | None = None


@dataclass(frozen=True, slots=True)
class _PackFormatInput:
    """Inputs for post-retrieval budget → pack → format."""

    request: AssembleRequest
    messages: list[Message]
    retrieval: RetrievalResult
    level: DegradationLevel
    started: float


@dataclass(frozen=True, slots=True)
class _AssemblyBuildInput:
    """Bundled fields for ``_build_assembly_result`` (CodeScene arity)."""

    request: AssembleRequest
    retrieval: RetrievalResult
    level: DegradationLevel
    budget: TokenBudget
    scored: list[ScoredMemory]
    packed: PackedMemories
    formatted: FormattedContext
    stages: _StageTimings
    policy: TokenizerFamilyPolicy


class ContextAssembler:
    """Retrieve → budget → score → pack → format with degradation classification."""

    def __init__(
        self,
        *,
        settings: ContextSettings,
        retriever: ParallelRetriever,
        deps: _AssemblerDeps | None = None,
    ) -> None:
        resolved = deps or _AssemblerDeps()
        self._settings = settings
        self._retriever = retriever
        self._catalog = resolved.catalog or default_catalog()
        self._budget = resolved.budget or BudgetCalculator(self._catalog)
        self._formatter = resolved.formatter or ContextFormatter(
            nonce_bytes=settings.formatter_nonce_bytes,
        )

    async def assemble(self, request: AssembleRequest) -> AssemblyResult:
        """Run the full assembly pipeline and classify L0–L2."""
        started = time.perf_counter()
        request = _with_memory_cap(request, self._settings.max_memories)
        messages = list(request.recent_messages)
        retrieval = await self._retrieve(request, messages)
        level, intentional_skip = _classify_degradation(retrieval, request.options)
        _log_degradation(level, intentional_skip, request, retrieval)
        return self._pack_and_format(
            _PackFormatInput(
                request=request,
                messages=messages,
                retrieval=retrieval,
                level=level,
                started=started,
            )
        )

    def _pack_and_format(self, inp: _PackFormatInput) -> AssemblyResult:
        """Budget → score → pack → format after retrieval / degradation classify."""
        request = inp.request
        retrieval = inp.retrieval
        directive_text = (
            retrieval.directive.content if retrieval.directive is not None else ""
        )
        t_budget = time.perf_counter()
        budget = self._budget.calculate(
            BudgetRequest(
                model=request.model,
                messages=inp.messages,
                directive=directive_text,
                tool_schemas=request.tool_schemas,
                nonce_bytes=self._settings.formatter_nonce_bytes,
            )
        )
        budget = _apply_available_tokens(budget, request.available_tokens)
        budget_ms = _elapsed_ms(t_budget)

        scored, ranking_ms = _score_candidates(retrieval, request.options, inp.level)
        policy = self._catalog.family_policy(
            self._catalog.for_model(request.model).tokenizer_family,
        )
        t_pack = time.perf_counter()
        packed = self._pack_scored(scored, budget.usable_budget, request.model, policy)
        packing_ms = _elapsed_ms(t_pack)

        t_fmt = time.perf_counter()
        formatted = self._formatter.format(
            FormatRequest(
                directive=retrieval.directive,
                recent_messages=inp.messages,
                packed=packed,
                tool_schemas=request.tool_schemas,
            )
        )
        stages = _StageTimings(
            budget_ms=budget_ms,
            ranking_ms=ranking_ms,
            packing_ms=packing_ms,
            formatting_ms=_elapsed_ms(t_fmt),
            total_ms=_elapsed_ms(inp.started),
        )
        return _build_assembly_result(
            _AssemblyBuildInput(
                request=request,
                retrieval=retrieval,
                level=inp.level,
                budget=budget,
                scored=scored,
                packed=packed,
                formatted=formatted,
                stages=stages,
                policy=policy,
            )
        )

    def _pack_scored(
        self,
        scored: Sequence[ScoredMemory],
        usable_budget: int,
        model: str,
        policy: TokenizerFamilyPolicy,
    ) -> PackedMemories:
        """Pack with raw+wrap costs, then trim for inter-memory separators (F4-028)."""
        nonce = representative_nonce(self._settings.formatter_nonce_bytes)
        cost_by_id = _wrap_aware_costs(scored, policy, nonce=nonce)
        packed = self._make_packer(model).pack(
            scored, usable_budget, cost_by_id=cost_by_id
        )
        return _trim_packed_for_wrap(
            _WrapTrimInput(
                packed=packed,
                scored=scored,
                usable_budget=usable_budget,
                policy=policy,
                nonce=nonce,
                cost_by_id=cost_by_id,
            )
        )

    async def _retrieve(
        self,
        request: AssembleRequest,
        messages: list[Message],
    ) -> RetrievalResult:
        retrieval_req = RetrievalRequest(
            org_id=request.org_id,
            agent_id=request.agent_id,
            query=request.query,
            model=request.model,
            recent_messages=messages,
        )
        retrieval = await self._retriever.retrieve(retrieval_req)
        return _apply_skip_options(retrieval, request.options)

    def _make_packer(self, model: str) -> ContextPacker:
        policy = self._catalog.family_policy(
            self._catalog.for_model(model).tokenizer_family,
        )
        return ContextPacker(
            policy,
            bucket_size=BUCKET_SIZE,
            dp_cell_ceiling=self._settings.packer_dp_cell_ceiling,
            max_consecutive_skips=self._settings.packer_max_consecutive_skips,
        )


def _with_memory_cap(request: AssembleRequest, default_cap: int) -> AssembleRequest:
    """Apply ``IBEX_CONTEXT_MAX_MEMORIES`` when the request sets no cap."""
    # A request-level ``max_memories`` (1..MAX_ASSEMBLY_OPTION_MEMORIES) always
    # wins. ``0`` from the request means "no request preference", so the
    # configured server cap applies; a configured cap of ``0`` keeps assembly
    # unlimited.
    if request.options.max_memories > 0 or default_cap <= 0:
        return request
    # ``dataclasses.replace`` is typed as returning ``DataclassInstance``; the
    # cast restores the concrete request type for callers and static analysis.
    return cast(
        "AssembleRequest",
        replace(
            request,
            options=replace(request.options, max_memories=default_cap),
        ),
    )


def _score_candidates(
    retrieval: RetrievalResult,
    options: AssemblyOptions,
    level: DegradationLevel,
) -> tuple[list[ScoredMemory], int]:
    t_rank = time.perf_counter()
    if level == "L2":
        scored: list[ScoredMemory] = []
    else:
        scored = score_retrieval_hits(
            retrieval.hot_memories + retrieval.cold_memories
        )
        if options.max_memories > 0:
            scored = scored[: options.max_memories]
    return scored, _elapsed_ms(t_rank)


@dataclass(frozen=True, slots=True)
class _StageTimings:
    budget_ms: int
    ranking_ms: int
    packing_ms: int
    formatting_ms: int
    total_ms: int


def _build_assembly_result(inp: _AssemblyBuildInput) -> AssemblyResult:
    metrics = _build_metrics(
        inp.retrieval,
        inp.stages,
        candidates_evaluated=inp.packed.candidates_evaluated,
    )
    logger.debug(
        "context_assembly_timings level=%s budget_ms=%s ranking_ms=%s "
        "packing_ms=%s formatting_ms=%s total_ms=%s candidates=%s",
        inp.level,
        metrics.budget_calculation_ms,
        metrics.ranking_ms,
        metrics.packing_ms,
        metrics.formatting_ms,
        metrics.total_ms,
        metrics.candidates_evaluated,
    )
    budget = inp.budget
    packed = inp.packed
    request = inp.request
    return AssemblyResult(
        formatted=inp.formatted,
        packed=packed,
        budget=budget,
        retrieval=inp.retrieval,
        metrics=metrics,
        degradation_level=inp.level,
        memories_used=_memories_used(inp.scored, packed, inp.policy),
        tokens_used=_complete_tokens_used(budget, packed),
        request_id=request.request_id,
        trace_id=request.trace_id,
        span_id=request.span_id,
    )


def _complete_tokens_used(budget: TokenBudget, packed: PackedMemories) -> int:
    """Report the complete assembled-context total, each component counted once."""
    return (
        budget.directive_tokens
        + budget.messages_tokens
        + budget.tool_schemas_tokens
        + budget.formatter_overhead_tokens
        + packed.total_tokens
    )


def _build_metrics(
    retrieval: RetrievalResult,
    stages: _StageTimings,
    *,
    candidates_evaluated: int,
) -> AssemblyMetricsSnapshot:
    return AssemblyMetricsSnapshot(
        budget_calculation_ms=stages.budget_ms,
        directive_load_ms=_outcome_ms(retrieval.directive_outcome.latency_ms),
        hot_memory_retrieval_ms=_outcome_ms(retrieval.hot_outcome.latency_ms),
        cold_memory_retrieval_ms=_outcome_ms(retrieval.cold_outcome.latency_ms),
        ranking_ms=stages.ranking_ms,
        packing_ms=stages.packing_ms,
        formatting_ms=stages.formatting_ms,
        total_ms=stages.total_ms,
        candidates_evaluated=candidates_evaluated,
    )


def _log_degradation(
    level: DegradationLevel,
    intentional_skip: bool,
    request: AssembleRequest,
    retrieval: RetrievalResult,
) -> None:
    if level == "L0":
        return
    logger.info(
        "context_assembly_degraded level=%s intentional_skip=%s "
        "org_id=%s agent_id=%s hot=%s cold=%s directive=%s",
        level,
        intentional_skip,
        request.org_id,
        request.agent_id,
        retrieval.hot_outcome.status,
        retrieval.cold_outcome.status,
        retrieval.directive_outcome.status,
    )


def _apply_skip_options(
    retrieval: RetrievalResult,
    options: AssemblyOptions,
) -> RetrievalResult:
    hot = [] if options.skip_hot_memories else retrieval.hot_memories
    cold = [] if options.skip_cold_memories else retrieval.cold_memories
    if hot is retrieval.hot_memories and cold is retrieval.cold_memories:
        return retrieval
    return RetrievalResult(
        directive=retrieval.directive,
        directive_outcome=retrieval.directive_outcome,
        hot_memories=hot,
        hot_outcome=retrieval.hot_outcome,
        cold_memories=cold,
        cold_outcome=retrieval.cold_outcome,
        recent_messages=retrieval.recent_messages,
        history_tokens=retrieval.history_tokens,
        sources_available=retrieval.sources_available,
    )


def _source_usable(*, skipped: bool, status: str) -> bool:
    """True when the branch produced memories (skip does not count as usable)."""
    return (not skipped) and status == "success"


def _classify_degradation(
    retrieval: RetrievalResult,
    options: AssemblyOptions,
) -> tuple[DegradationLevel, bool]:
    """Return (level, intentional_skip).

    Usable = non-skipped branch with ``success``. Intentional skips are flagged
    separately for logs; they never inflate L0 when the other side is empty.
    """
    hot_usable = _source_usable(
        skipped=options.skip_hot_memories,
        status=retrieval.hot_outcome.status,
    )
    cold_usable = _source_usable(
        skipped=options.skip_cold_memories,
        status=retrieval.cold_outcome.status,
    )
    intentional = options.skip_hot_memories or options.skip_cold_memories

    if hot_usable and cold_usable:
        return "L0", False
    if not hot_usable and not cold_usable:
        return "L2", intentional
    return "L1", intentional


def _memories_used(
    scored: list[ScoredMemory],
    packed: PackedMemories,
    policy: TokenizerFamilyPolicy,
) -> tuple[MemoryUsedRecord, ...]:
    """Emit every scored candidate with pack inclusion / budget / unexamined exclusion."""
    included = {item.memory_id for item in packed.memories}
    budget_excluded = packed.budget_excluded_ids
    estimates = packed.token_estimates
    records: list[MemoryUsedRecord] = []
    for item in scored:
        if item.memory_id in included:
            exclusion = "included"
        elif item.memory_id in budget_excluded:
            exclusion = "budget"
        else:
            # Proto MemoryUsed.exclusion: included|budget|filter|truncated|failed|unknown
            exclusion = "filter"
        # Reuse packer estimates on the assemble hot path; avoid a second
        # estimate_tokens pass when the packer already counted this candidate.
        if item.memory_id in estimates:
            token_estimate = estimates[item.memory_id]
        else:
            token_estimate, _ = estimate_tokens(item.content, policy)
        records.append(_memory_used(item, exclusion=exclusion, token_estimate=token_estimate))
    return tuple(records)


def _wrap_aware_costs(
    scored: Sequence[ScoredMemory],
    policy: TokenizerFamilyPolicy,
    *,
    nonce: str,
) -> dict[str, int]:
    """Per-memory packing cost = raw content tokens + formatter wrap delta."""
    costs: dict[str, int] = {}
    for item in scored:
        raw = int(estimate_tokens(item.content, policy)[0])
        wrap = _memory_wrap_delta(item, policy, nonce=nonce, raw_tokens=raw)
        costs[item.memory_id] = max(0, raw) + wrap
    return costs


def _memory_wrap_delta(
    item: ScoredMemory,
    policy: TokenizerFamilyPolicy,
    *,
    nonce: str,
    raw_tokens: int | None = None,
) -> int:
    """Extra tokens from formatter wrap/escape beyond raw content estimate.

    Empty content still emits tags/nonce, so wrapper cost is never skipped.
    """
    raw = (
        int(raw_tokens)
        if raw_tokens is not None
        else int(estimate_tokens(item.content, policy)[0])
    )
    wrapped, _ = estimate_wrapped_memory_tokens(
        WrappedMemoryEstimate(
            content=item.content,
            memory_id=item.memory_id,
            category=item.category,
            policy=policy,
            nonce=nonce,
        )
    )
    return max(0, int(wrapped) - max(0, raw))


def _raw_token_estimate(
    item: ScoredMemory,
    estimates: Mapping[str, int],
    policy: TokenizerFamilyPolicy,
) -> int:
    if item.memory_id in estimates:
        return int(estimates[item.memory_id])
    return int(estimate_tokens(item.content, policy)[0])


def _memory_separator_tokens(count: int, policy: TokenizerFamilyPolicy) -> int:
    """``ContextFormatter._format_memories`` joins blocks with ``N-1`` newlines."""
    if count <= 1:
        return 0
    sep, _ = estimate_tokens("\n", policy)
    return (count - 1) * int(sep)


@dataclass(frozen=True, slots=True)
class _WrapCostContext:
    """Shared raw/wrap costing inputs for trim + refill (keeps arity low)."""

    policy: TokenizerFamilyPolicy
    nonce: str
    estimates: Mapping[str, int]
    cost_by_id: Mapping[str, int] | None = None


@dataclass(frozen=True, slots=True)
class _WrapTrimInput:
    packed: PackedMemories
    scored: Sequence[ScoredMemory]
    usable_budget: int
    policy: TokenizerFamilyPolicy
    nonce: str
    cost_by_id: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class _WrapTrimRebuild:
    packed: PackedMemories
    remaining: list[ScoredMemory]
    dropped_ids: set[str]
    estimates: Mapping[str, int]
    policy: TokenizerFamilyPolicy
    cost_by_id: Mapping[str, int]


def _item_wrap_tokens(item: ScoredMemory, raw: int, ctx: _WrapCostContext) -> int:
    costs = ctx.cost_by_id
    if costs is not None and item.memory_id in costs:
        return max(0, int(costs[item.memory_id]) - max(0, raw))
    return _memory_wrap_delta(item, ctx.policy, nonce=ctx.nonce, raw_tokens=raw)


def _selection_raw_and_wrap(
    remaining: Sequence[ScoredMemory],
    ctx: _WrapCostContext,
) -> tuple[int, int]:
    raw_total = 0
    wrap_total = 0
    for item in remaining:
        raw = _raw_token_estimate(item, ctx.estimates, ctx.policy)
        raw_total += max(0, raw)
        wrap_total += _item_wrap_tokens(item, raw, ctx)
    wrap_total += _memory_separator_tokens(len(remaining), ctx.policy)
    return raw_total, wrap_total


def _drop_lowest_score(remaining: list[ScoredMemory]) -> str:
    drop_at = min(
        range(len(remaining)),
        key=lambda j: (remaining[j].composite_score, remaining[j].memory_id),
    )
    return remaining.pop(drop_at).memory_id


def _selection_fits_budget(
    remaining: Sequence[ScoredMemory],
    usable_budget: int,
    ctx: _WrapCostContext,
) -> bool:
    raw_total, wrap_total = _selection_raw_and_wrap(remaining, ctx)
    return raw_total + wrap_total <= usable_budget


def _drop_until_wrap_fits(
    remaining: list[ScoredMemory],
    usable_budget: int,
    ctx: _WrapCostContext,
) -> set[str]:
    dropped: set[str] = set()
    while remaining and not _selection_fits_budget(remaining, usable_budget, ctx):
        dropped.add(_drop_lowest_score(remaining))
    return dropped


def _try_append_if_fits(
    out: list[ScoredMemory],
    item: ScoredMemory,
    usable_budget: int,
    ctx: _WrapCostContext,
) -> bool:
    trial = [*out, item]
    if not _selection_fits_budget(trial, usable_budget, ctx):
        return False
    out.append(item)
    return True


def _greedy_wrap_refill(
    chosen: list[ScoredMemory],
    scored: Sequence[ScoredMemory],
    usable_budget: int,
    ctx: _WrapCostContext,
) -> list[ScoredMemory]:
    """Add highest-score unused candidates that still fit with wrap+separators."""
    chosen_ids = {m.memory_id for m in chosen}
    out = list(chosen)
    ordered = sorted(scored, key=lambda m: (-m.composite_score, m.memory_id))
    for item in ordered:
        if item.memory_id in chosen_ids:
            continue
        if _try_append_if_fits(out, item, usable_budget, ctx):
            chosen_ids.add(item.memory_id)
    return out


def _dropped_after_refill(
    remaining: Sequence[ScoredMemory],
    refilled: Sequence[ScoredMemory],
    prior_excluded: frozenset[str],
    already_dropped: set[str],
) -> set[str]:
    final_ids = {m.memory_id for m in refilled}
    # Refill may restore an ID that drop-until-fit removed; exclude those.
    dropped = set(already_dropped) - final_ids
    dropped.update(m.memory_id for m in remaining if m.memory_id not in final_ids)
    # Packer-examined candidates not in the final wrap-fit set stay budget-excluded.
    dropped.update(mid for mid in prior_excluded if mid not in final_ids)
    return dropped


def _wrapped_total_tokens(
    remaining: Sequence[ScoredMemory],
    estimates: Mapping[str, int],
    policy: TokenizerFamilyPolicy,
    cost_by_id: Mapping[str, int],
) -> int:
    """Sum wrap-aware packing costs for retained memories (matches packer totals)."""
    total = 0
    for item in remaining:
        if item.memory_id in cost_by_id:
            total += max(0, int(cost_by_id[item.memory_id]))
        else:
            total += max(0, _raw_token_estimate(item, estimates, policy))
    return total


def _rebuild_after_wrap_trim(args: _WrapTrimRebuild) -> PackedMemories:
    prior_ids = {m.memory_id for m in args.packed.memories}
    final_ids = {m.memory_id for m in args.remaining}
    refilled = final_ids - prior_ids
    dropped_from_selection = prior_ids - final_ids
    return PackedMemories(
        memories=tuple(args.remaining),
        total_tokens=_wrapped_total_tokens(
            args.remaining, args.estimates, args.policy, args.cost_by_id
        ),
        total_score=sum(m.composite_score for m in args.remaining),
        skipped_count=(
            args.packed.skipped_count + len(dropped_from_selection) - len(refilled)
        ),
        was_budget_reached=bool(args.dropped_ids),
        path=args.packed.path,
        candidates_evaluated=args.packed.candidates_evaluated,
        budget_excluded_ids=frozenset(args.dropped_ids),
        token_estimates=dict(args.estimates),
    )


def _trim_packed_for_wrap(inp: _WrapTrimInput) -> PackedMemories:
    """Fit selection under usable_budget including wrap and memory separators.

    Drops lowest-score packed items when over budget, then greedily refills
    from the full scored set so a wrap-oversized high-score singleton cannot
    leave a feasible lower-score subset on the table.
    """
    packed = inp.packed
    if inp.usable_budget <= 0:
        return packed
    estimates = dict(packed.token_estimates)
    ctx = _WrapCostContext(
        policy=inp.policy,
        nonce=inp.nonce,
        estimates=estimates,
        cost_by_id=inp.cost_by_id,
    )
    remaining = list(packed.memories)
    dropped_ids = _drop_until_wrap_fits(remaining, inp.usable_budget, ctx)
    refilled = _greedy_wrap_refill(remaining, inp.scored, inp.usable_budget, ctx)
    dropped_ids = _dropped_after_refill(
        remaining, refilled, packed.budget_excluded_ids, dropped_ids
    )
    unchanged = not dropped_ids and len(refilled) == len(packed.memories)
    if unchanged:
        return packed
    return _rebuild_after_wrap_trim(
        _WrapTrimRebuild(
            packed=packed,
            remaining=refilled,
            dropped_ids=dropped_ids,
            estimates=estimates,
            policy=inp.policy,
            cost_by_id=inp.cost_by_id,
        )
    )


def _memory_wrap_reserve(
    scored: Sequence[ScoredMemory],
    usable_budget: int,
    policy: TokenizerFamilyPolicy,
    *,
    nonce: str,
) -> int:
    """Sum wrap deltas for a greedy content+wrap fit under ``usable_budget``."""
    if usable_budget <= 0 or not scored:
        return 0
    order = sorted(scored, key=lambda m: (-m.composite_score, m.memory_id))
    used = 0
    reserve = 0
    for item in order:
        raw = int(estimate_tokens(item.content, policy)[0])
        wrap = _memory_wrap_delta(item, policy, nonce=nonce, raw_tokens=raw)
        cost = max(0, raw) + wrap
        if cost <= 0 or cost > usable_budget - used:
            continue
        reserve += wrap
        used += cost
    return reserve


def _apply_available_tokens(budget: TokenBudget, available_tokens: int) -> TokenBudget:
    """When available_tokens > 0, cap usable_budget to the caller-requested ceiling."""
    if available_tokens <= 0 or available_tokens >= budget.usable_budget:
        return budget
    return TokenBudget(
        context_window=budget.context_window,
        response_reserve=budget.response_reserve,
        safety_buffer=budget.safety_buffer,
        usable_budget=available_tokens,
        directive_tokens=budget.directive_tokens,
        messages_tokens=budget.messages_tokens,
        is_constrained=available_tokens < MIN_VIABLE_MEMORY_BUDGET,
        estimate_kind=budget.estimate_kind,
        tool_schemas_tokens=budget.tool_schemas_tokens,
        formatter_overhead_tokens=budget.formatter_overhead_tokens,
    )


def _memory_used(
    item: ScoredMemory,
    *,
    exclusion: str,
    token_estimate: int,
) -> MemoryUsedRecord:
    # Interim packer score only; wire does not yet expose recency/usefulness.
    return MemoryUsedRecord(
        memory_id=item.memory_id,
        composite_score=float(item.composite_score),
        relevance_score=float(item.hit.similarity),
        recency_score=0.0,
        usefulness_score=0.0,
        rank=int(item.hit.rank),
        category=item.category,
        exclusion=exclusion,
        similarity=float(item.hit.similarity),
        confidence=float(item.hit.confidence),
        token_estimate=token_estimate,
    )


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000.0))


def _outcome_ms(latency_ms: float) -> int:
    return max(0, round(latency_ms))
