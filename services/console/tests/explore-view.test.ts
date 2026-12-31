import { describe, expect, it } from "vitest"

import type { OperatorTrace, OperatorTraceDetail } from "../shared/operator/contracts"
import {
  activeExploreView,
  applyExploreView,
  clearExploreFilters,
  exploreFacets,
  exploreHref,
  explorePreviewFacts,
  exploreRequest,
  exploreRunRows,
  groupExploreRows,
  parseExploreView,
  runEvidenceSections,
  runKpis,
  runRecall,
  runSpanKind,
  runWaterfall,
  savedExploreView,
  sortExploreRows,
  toggleExploreFacet,
} from "../app/lib/explore-view"

const OBSERVED_AT = "2026-11-24T11:52:00Z"
const RUN_ID = "c41d09aa-7f31-4b6e-9d2a-60c1b84e5a07"

function trace(overrides: Partial<OperatorTrace> = {}): OperatorTrace {
  return {
    trace_id: "trace-1",
    run_id: RUN_ID,
    request_id: "request-1",
    agent_id: "agent-1",
    session_id: "session-1",
    checkpoint_id: null,
    status: "ok",
    error_code: null,
    started_at: "2026-11-24T11:41:02Z",
    ended_at: "2026-11-24T11:41:32Z",
    duration_ms: 30_000,
    evidence: {
      schema_version: "evidence.v1",
      capture_mode: "metadata",
      completeness: "complete",
      sample_decision: "kept",
      freshness: "fresh",
      retention: "unknown",
      source: "postgres.evidence_runs",
      source_watermark: "outbox:1",
      publication_state: "published",
      ingestion_lag_ms: 0,
      policy_version: "operator.trace-read.v1",
      observed_at: OBSERVED_AT,
    },
    ...overrides,
  }
}

function failing(): OperatorTrace {
  return trace({
    trace_id: "trace-2",
    run_id: "8c1d09aa-7f31-4b6e-9d2a-60c1b84e5a07",
    status: "error",
    error_code: "provider_timeout",
    duration_ms: 900,
    started_at: "2026-11-24T11:39:02Z",
    evidence: { ...trace().evidence, completeness: "partial", publication_state: "failed" },
  })
}

function detail(overrides: Partial<OperatorTraceDetail> = {}): OperatorTraceDetail {
  return {
    ...trace(),
    schema_version: "operator.trace-detail.v1",
    unavailable_sections: [],
    spans: [
      {
        span_id: "span-root",
        parent_span_id: null,
        operation_kind: "proxy.request",
        status: "ok",
        error_code: null,
        started_at: "2026-11-24T11:41:02.000Z",
        ended_at: "2026-11-24T11:41:32.000Z",
      },
      {
        span_id: "span-model",
        parent_span_id: "span-root",
        operation_kind: "model.call",
        status: "error",
        error_code: "deadline_exceeded",
        started_at: "2026-11-24T11:41:02.100Z",
        ended_at: "2026-11-24T11:41:31.000Z",
      },
      {
        span_id: "span-open",
        parent_span_id: "span-root",
        operation_kind: "retrieval.recall.query",
        status: "ok",
        error_code: null,
        started_at: "2026-11-24T11:41:02.200Z",
        ended_at: null,
      },
    ],
    assembly: {
      budget_calculation_ms: 2,
      directive_load_ms: 4,
      hot_memory_retrieval_ms: 21,
      cold_memory_retrieval_ms: 8,
      ranking_ms: 6,
      packing_ms: 5,
      formatting_ms: 3,
      total_ms: 49,
      candidates_evaluated: 18,
    },
    candidates: [
      {
        memory_id: "aaaaaaaa-1111-4111-8111-111111111111",
        retrieval_rank: 3,
        final_rank: 2,
        delta_rank: 1,
        category: "preference",
        token_estimate: 612,
        exclusion: "included",
        score_schema: "composite.v1",
        composite_score: 0.91,
      },
      {
        memory_id: "bbbbbbbb-2222-4222-8222-222222222222",
        retrieval_rank: 5,
        final_rank: null,
        delta_rank: -2,
        category: null,
        token_estimate: null,
        exclusion: "budget",
        score_schema: "composite.v1",
        composite_score: 0.41,
      },
    ],
    directive: { directive_version_id: null, content_hash: "9be2c1", schema_version: "directive.v1" },
    tools: [
      { tool_name: "lookup_order", status: "ok", error_code: null, started_at: null, ended_at: null },
    ],
    score_schema_note: null,
    ...overrides,
  }
}

describe("explore URL state", () => {
  it("folds a legacy request filter into the one query state", () => {
    const { state, error } = parseExploreView({ limit: "25", status: "ok", completeness: "partial" })
    expect(error).toBeNull()
    expect(state.live.limit).toBe(25)
    expect(state.query.clauses).toEqual([
      { type: "filter", field: "status", value: "ok", wildcard: false, negated: false },
      { type: "filter", field: "evidence", value: "partial", wildcard: false, negated: false },
    ])
    expect(exploreHref(state)).toBe("/explore?q=status%3Aok+evidence%3Apartial&limit=25")
  })

  it("refuses an unknown field instead of fetching a wider search", () => {
    const { error } = parseExploreView({ unknown: "1" })
    expect(error).toBe("Unknown query field: unknown")
  })

  it("rebuilds the request the list read sends, with a single value per field", () => {
    const { state } = parseExploreView({
      limit: "25",
      q: "status:ok duration:>5s",
      from: "2026-11-24T00:00:00Z",
      to: "2026-11-24T12:00:00Z",
    })
    const request = exploreRequest(state)
    expect(request.get("status")).toBe("ok")
    expect(request.get("limit")).toBe("25")
    expect(request.get("started_after")).toBe("2026-11-24T00:00:00Z")
    expect(request.get("started_before")).toBe("2026-11-24T12:00:00Z")
    expect(request.get("q")).toBeNull()
  })

  it("sends no status when more than one value is selected, and filters locally instead", () => {
    const { state } = parseExploreView({ q: "status:(ok OR error)" })
    expect(exploreRequest(state).get("status")).toBeNull()
    expect(state.query.clauses).toHaveLength(1)
  })

  it("round-trips a saved view and clears the filters without dropping the sort", () => {
    const { state } = parseExploreView({ sort: "-duration", q: "status:error" })
    const view = savedExploreView("failed")
    expect(view).toBeDefined()
    const applied = applyExploreView(state, view!)
    expect(activeExploreView(applied)).toBe("failed")
    const cleared = clearExploreFilters(applied.query)
    expect(cleared.clauses).toEqual([])
    expect(cleared.sort).toEqual({ field: "duration", direction: "desc" })
  })

  it("toggles one facet value without touching the others", () => {
    const { state } = parseExploreView({ q: "status:error" })
    const next = toggleExploreFacet(state.query, "evidence", "partial", true)
    expect(next.clauses).toHaveLength(2)
    const off = toggleExploreFacet(next, "evidence", "partial", false)
    expect(off.clauses).toEqual(state.query.clauses)
  })
})

describe("explore rows", () => {
  const agents = [{ id: "agent-1", name: "Support Concierge", slug: "support-concierge" }]

  it("joins the agent name and keeps an id when the agent is outside the page", () => {
    const rows = exploreRunRows([trace(), failing()], agents)
    expect(rows.map((row) => row.agentName)).toEqual(["Support Concierge", "Support Concierge"])
    const unknown = exploreRunRows([trace({ agent_id: "agent-9" })], agents)
    expect(unknown[0]?.agentName).toBeNull()
    expect(unknown[0]?.agentId).toBe("agent-9")
  })

  it("orders newest first and scales the duration bar against the page's slowest row", () => {
    const rows = exploreRunRows([failing(), trace()], agents)
    expect(rows.map((row) => row.id)).toEqual([RUN_ID, "8c1d09aa-7f31-4b6e-9d2a-60c1b84e5a07"])
    expect(rows[0]?.durationShare).toBe(1)
    expect(rows[1]?.durationShare).toBeCloseTo(900 / 30_000)
    expect(rows[1]?.durationLabel).toBe("900 ms")
  })

  it("counts facets over the page and never over the organization", () => {
    const facets = exploreFacets(exploreRunRows([trace(), failing()], agents))
    const byField = Object.fromEntries(facets.map((facet) => [facet.field, facet.values]))
    expect(byField.status).toEqual([
      { value: "ok", label: "ok", count: 1 },
      { value: "error", label: "error", count: 1 },
    ])
    expect(byField.evidence?.find((value) => value.value === "partial")?.count).toBe(1)
    expect(byField.duration?.find((value) => value.value === "under-1s")?.count).toBe(1)
    expect(byField.duration?.find((value) => value.value === "over-5s")?.count).toBe(1)
  })

  it("groups by agent without inventing a group for a run with no agent", () => {
    const rows = exploreRunRows([trace(), failing(), trace({ agent_id: null, run_id: "9d1d09aa-7f31-4b6e-9d2a-60c1b84e5a07" })], agents)
    const groups = groupExploreRows(rows, "agent")
    expect(groups.map((group) => group.label)).toEqual(["Support Concierge", "no agent"])
    expect(groups[1]?.rows).toHaveLength(1)
    expect(groupExploreRows(rows, null)[0]?.key).toBe("all")
  })

  it("sorts by the declared field without silently changing direction", () => {
    const rows = exploreRunRows([trace(), failing()], agents)
    expect(sortExploreRows(rows, { field: "duration", direction: "desc" })[0]?.durationMs).toBe(30_000)
    expect(sortExploreRows(rows, { field: "duration", direction: "asc" })[0]?.durationMs).toBe(900)
    expect(sortExploreRows(rows, { field: "status", direction: "asc" })[0]?.status).toBe("error")
  })

  it("serves Duration in the preview facts and keeps unserved rows not exposed", () => {
    const [served] = exploreRunRows([trace()], agents)
    const facts = explorePreviewFacts(served ?? null)
    const byLabel = Object.fromEntries(facts.map((fact) => [fact.label, fact]))
    expect(byLabel.Duration).toEqual({ label: "Duration", value: "30.0 s", exposed: true })
    expect(byLabel.Model).toEqual({ label: "Model", value: "not exposed", exposed: false })
    expect(byLabel.Directive?.exposed).toBe(false)
    expect(byLabel.Recalled?.exposed).toBe(false)

    const [noDuration] = exploreRunRows([trace({ duration_ms: null })], agents)
    expect(explorePreviewFacts(noDuration ?? null).find((fact) => fact.label === "Duration")).toEqual({
      label: "Duration",
      value: "—",
      exposed: false,
    })
    expect(explorePreviewFacts(null)).toEqual([])
  })
})

describe("run detail", () => {
  it("places spans on the run's own axis and counts an open span instead of drawing it", () => {
    const waterfall = runWaterfall(detail())
    expect(waterfall.spans.map((span) => [span.name, span.start, span.duration, span.depth])).toEqual([
      ["proxy.request", 0, 30_000, 0],
      ["model.call", 100, 28_900, 1],
    ])
    expect(waterfall.open).toBe(1)
    expect(waterfall.complete).toBe(false)
    expect(waterfall.errorCount).toBe(1)
    expect(waterfall.total).toBe(30_000)
  })

  it("maps a free-form operation name onto a display kind and keeps the unknown neutral", () => {
    expect(runSpanKind("tool.lookup_order")).toBe("tool")
    expect(runSpanKind("policy.evaluate")).toBe("policy")
    expect(runSpanKind("retrieval.recall.query")).toBe("retrieval")
    expect(runSpanKind("provider.complete")).toBe("llm")
    expect(runSpanKind("something.else")).toBe("internal")
  })

  it("reads rank movement and exclusion code, and nothing the contract does not carry", () => {
    const recall = runRecall(detail())
    expect(recall.recalled).toBe(2)
    expect(recall.packed).toBe(1)
    expect(recall.excluded).toBe(1)
    expect(recall.rows[0]?.why).toBe("moved up 1")
    expect(recall.rows[0]?.scoreShare).toBe(1)
    expect(recall.rows[1]?.outcomeLabel).toBe("Budget")
    expect(recall.rows[1]?.finalRank).toBeNull()
  })

  it("says an unavailable section is unrecorded and keeps the delivery state separate", () => {
    const sections = runEvidenceSections(detail({ unavailable_sections: ["spans", "content"] }))
    const byId = Object.fromEntries(sections.map((section) => [section.id, section]))
    expect(byId.sections?.value).toBe("2")
    expect(byId.sections?.note).toBe("Span timings, Prompt and completion")
    expect(byId.delivery?.value).toBe("Published")
    expect(byId.model?.value).toBe("1 span")
    expect(byId.tools?.value).toBe("1 recorded")
  })

  it("reports packed tokens as not exposed rather than summing candidate estimates", () => {
    const kpis = runKpis(detail())
    const packed = kpis.find((kpi) => kpi.id === "packed-tokens")
    expect(packed?.value).toBe("Not exposed")
    expect(kpis.find((kpi) => kpi.id === "recalled")?.detail).toBe("1 packed · 1 excluded")
    expect(kpis.find((kpi) => kpi.id === "evidence")?.value).toBe("Complete")
  })
})
