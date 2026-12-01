import { describe, expect, it } from "vitest"

import { OperatorEvidenceDeletionsSchema, OperatorEvidenceSummarySchema } from "../shared/operator/contracts"
import {
  buildEvidenceActionItems,
  capturePolicyRows,
  completenessBands,
  completenessShare,
  deletionsRows,
  deliveryChain,
  evidenceActionCounts,
  evidenceKpis,
  evidenceAttentionMessage,
  evidenceAttentionState,
  EVIDENCE_ATTENTION_NOTHING,
  evidenceUnacceptableReason,
  evidenceVerdict,
  evidenceViewQueryString,
  filterEvidenceActions,
  parseEvidenceView,
  serializeEvidenceView,
  type EvidenceViewState,
} from "../app/lib/evidence-view"
import { latestErasureJob, storeReceiptRows } from "../app/lib/evidence-erasure"

function summary(overrides: Partial<Record<string, unknown>> = {}) {
  return OperatorEvidenceSummarySchema.parse({
    schema_version: "operator.evidence.summary.v1",
    range: "24h",
    window_start: "2026-11-29T12:00:00Z",
    window_end: "2026-11-30T12:00:00Z",
    observed_at: "2026-11-30T12:00:05Z",
    runs_total: 1184,
    capture_complete_runs: 1089,
    completeness: {
      complete: 1089,
      partial: 38,
      sampled: 20,
      late: 12,
      redacted: 10,
      expired: 6,
      deleted: 5,
      simulated: 4,
    },
    statuses: { ok: 1150, error: 34 },
    last_run_at: "2026-11-30T11:58:00Z",
    delivery: { pending: 6, in_flight: 2, delivered: 1170, failed: 4, poison: 2 },
    oldest_unsettled_at: "2026-11-30T11:02:00Z",
    last_delivered_at: "2026-11-30T11:59:00Z",
    capture_policy: { mode: "metadata_only", agent_overrides: 2 },
    legal_hold: { active: false, since: null },
    ...overrides,
  })
}

function deletions(overrides: Partial<Record<string, unknown>> = {}) {
  return OperatorEvidenceDeletionsSchema.parse({
    schema_version: "operator.evidence.deletions.v1",
    range: "24h",
    window_start: "2026-11-29T12:00:00Z",
    window_end: "2026-11-30T12:00:00Z",
    observed_at: "2026-11-30T12:00:05Z",
    tombstones: {
      events: { forgotten: 12, expired: 31, purged: 9 },
      pending: 3,
      oldest_pending_at: "2026-11-30T08:30:00Z",
      last_event_at: "2026-11-30T11:10:00Z",
      tombstoned_memories: 52,
    },
    erasures: { pending: 1, running: 0, succeeded: 6, failed: 1, hold_blocked: 0 },
    jobs: [
      {
        id: "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f",
        status: "failed",
        created_at: "2026-11-30T08:30:00Z",
        finished_at: "2026-11-30T08:32:00Z",
        receipts: [
          { store: "postgres", status: "verified", verified_absent_at: "2026-11-30T08:30:20Z" },
          { store: "objectstore", status: "verified", verified_absent_at: "2026-11-30T08:31:00Z" },
          { store: "clickhouse", status: "failed", verified_absent_at: null },
        ],
      },
      {
        id: "9b02aa11-0000-4000-8000-000000000000",
        status: "succeeded",
        created_at: "2026-11-30T06:00:00Z",
        finished_at: "2026-11-30T06:02:00Z",
        receipts: [{ store: "postgres", status: "verified", verified_absent_at: "2026-11-30T06:00:30Z" }],
      },
    ],
    jobs_truncated: false,
    audit: {
      entries: 1204,
      first_seq: 1,
      last_seq: 1204,
      continuity_ok: true,
      broken_at_seq: null,
      last_row_hash: "sha256:9f2c4a1f0b3d",
    },
    ...overrides,
  })
}

describe("evidence view codec", () => {
  it("defaults to the coverage view over 24 hours", () => {
    expect(parseEvidenceView({})).toEqual({ tab: "coverage", range: "24h", q: "", view: "needs_action" })
  })

  it("round-trips every state through the URL", () => {
    const state: EvidenceViewState = { tab: "tombstones", range: "30d", q: "clickhouse", view: "erasures" }
    expect(parseEvidenceView(Object.fromEntries(serializeEvidenceView(state)))).toEqual(state)
  })

  it("omits the default tab and view", () => {
    expect(evidenceViewQueryString({ tab: "coverage", range: "7d", q: "", view: "needs_action" })).toBe("range=7d")
  })

  it("keeps the tab and range a legacy link carried", () => {
    expect(parseEvidenceView({ tab: "redaction", range: "7d" })).toMatchObject({ tab: "redaction", range: "7d" })
  })

  it("refuses a state it cannot reproduce and keeps what parses", () => {
    expect(evidenceUnacceptableReason({ range: "90d" })).toBe("unknown range “90d”")
    expect(evidenceUnacceptableReason({ tab: "charts" })).toBe("unknown view “charts”")
    expect(evidenceUnacceptableReason({ view: "everything_else" })).toBe("unknown saved view “everything_else”")
    expect(evidenceUnacceptableReason({ agent: "x" })).toBe("unknown field “agent”")
    expect(() => parseEvidenceView({ range: "90d" }, true)).toThrow()
    expect(parseEvidenceView({ range: "90d", tab: "tombstones" })).toMatchObject({ range: "24h", tab: "tombstones" })
  })

  it("bounds the free-text filter", () => {
    expect(parseEvidenceView({ q: "x".repeat(400) }).q).toHaveLength(240)
  })
})

describe("evidence verdict", () => {
  it("is healthy only when every axis settled", () => {
    const verdict = evidenceVerdict({
      summary: summary({
        runs_total: 10,
        capture_complete_runs: 10,
        completeness: { complete: 10, partial: 0, sampled: 0, late: 0, redacted: 0, expired: 0, deleted: 0, simulated: 0 },
        delivery: { pending: 0, in_flight: 0, delivered: 10, failed: 0, poison: 0 },
      }),
      deletions: deletions({ erasures: { pending: 0, running: 0, succeeded: 6, failed: 0, hold_blocked: 0 } }),
      loading: false,
      authIssue: false,
      failed: false,
    })
    expect(verdict.tone).toBe("healthy")
    expect(verdict.title).toContain("complete capture")
  })

  it("says capture is mostly complete at ninety percent", () => {
    const verdict = evidenceVerdict({
      summary: summary(),
      deletions: deletions(),
      loading: false,
      authIssue: false,
      failed: false,
    })
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("Capture is mostly complete.")
    expect(verdict.body).toContain("1,089 of 1,184 runs hold a complete capture")
    expect(verdict.body).toContain("2 were poisoned")
  })

  it("never renders a verdict without a read", () => {
    const verdict = evidenceVerdict({ summary: null, deletions: null, loading: false, authIssue: false, failed: true })
    expect(verdict.title).toBe("Evidence summary unavailable")
    expect(verdict.tone).toBe("unknown")
  })

  it("names a refused session before an unavailable read", () => {
    const verdict = evidenceVerdict({ summary: null, deletions: null, loading: false, authIssue: true, failed: false })
    expect(verdict.title).toContain("operator session")
  })
})

describe("evidence figures", () => {
  it("derives every figure from a returned field", () => {
    const { kpis, missing } = evidenceKpis({ summary: summary(), deletions: deletions() })
    expect(missing).toEqual([])
    expect(kpis.map((kpi) => [kpi.label, kpi.value])).toEqual([
      ["Runs", "1,184"],
      ["Complete", "92.0%"],
      ["Partial", "38"],
      ["Delivery unsettled", "14"],
      ["Erasures needing action", "1"],
      ["Audit chain", "ok"],
    ])
  })

  it("omits the figures a missing read served, and says which", () => {
    const { kpis, missing } = evidenceKpis({ summary: null, deletions: deletions() })
    expect(missing).toEqual(["summary"])
    expect(kpis.map((kpi) => kpi.id)).toEqual(["erasures", "audit"])
  })

  it("is null, not zero, when no run was counted", () => {
    expect(completenessShare(summary({ runs_total: 0, capture_complete_runs: 0 }))).toBeNull()
  })

  it("maps the chain to the board's four stages", () => {
    expect(deliveryChain(summary()).map((node) => [node.label, node.value, node.tone])).toEqual([
      ["Capture", "1,184", "ok"],
      ["Outbox", "8", "warn"],
      ["Relay", "1,170", "ok"],
      ["Projection", "6", "crit"],
    ])
  })

  it("reads the capture policy and the deletion counts", () => {
    expect(capturePolicyRows(summary()).map((row) => [row.label, row.value])).toEqual([
      ["Default", "metadata_only"],
      ["Agent overrides", "2"],
      ["Legal hold", "inactive"],
    ])
    expect(deletionsRows(deletions()).map((row) => [row.label, row.value])).toEqual([
      ["Forgotten", "12"],
      ["Expired", "31"],
      ["Purged", "9"],
      ["Pending", "3"],
      ["Tombstoned memories", "52"],
    ])
    expect(capturePolicyRows(null)).toEqual([])
    expect(deletionsRows(null)).toEqual([])
  })
})

describe("needs-action rows", () => {
  it("builds one row per thing a person can act on", () => {
    const items = buildEvidenceActionItems({ summary: summary(), deletions: deletions() })
    expect(items.map((item) => item.kind)).toEqual([
      "erasure_failed",
      "delivery_poison",
      "delivery_failed",
      "delivery_pending",
    ])
    expect(items[0]?.href).toBe("/evidence/erasure/7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f")
    expect(items[1]?.href).toBe("/evidence/deliveries?state=poison")
    expect(items[3]?.title).toBe("8 deliveries not settled")
  })

  it("builds no row for a zero", () => {
    const items = buildEvidenceActionItems({
      summary: summary({ delivery: { pending: 0, in_flight: 0, delivered: 10, failed: 0, poison: 0 } }),
      deletions: deletions({ erasures: { pending: 0, running: 0, succeeded: 6, failed: 0, hold_blocked: 0 } }),
    })
    expect(items).toEqual([])
  })

  it("filters by saved view and by free text", () => {
    const items = buildEvidenceActionItems({ summary: summary(), deletions: deletions() })
    expect(filterEvidenceActions(items, { q: "", view: "poisoned" }).map((item) => item.kind)).toEqual([
      "delivery_poison",
    ])
    expect(filterEvidenceActions(items, { q: "", view: "erasures" }).map((item) => item.kind)).toEqual([
      "erasure_failed",
    ])
    expect(filterEvidenceActions(items, { q: "clickhouse", view: "needs_action" }).map((item) => item.kind)).toEqual([
      "erasure_failed",
    ])
    expect(evidenceActionCounts(items).everything).toBe(4)
  })

  it("marks a hold block with the summary's hold state", () => {
    const items = buildEvidenceActionItems({
      summary: summary({
        legal_hold: { active: true, since: "2026-11-01T00:00:00Z" },
        delivery: { pending: 0, in_flight: 0, delivered: 10, failed: 0, poison: 0 },
      }),
      deletions: deletions({ erasures: { pending: 0, running: 0, succeeded: 1, failed: 0, hold_blocked: 2 } }),
    })
    expect(items).toHaveLength(1)
    expect(items[0]?.kind).toBe("erasure_hold")
    expect(items[0]?.detail).toContain("2026-11-01T00:00:00Z")
  })
})

describe("completeness fold and receipts", () => {
  it("converts counts to a share per bucket", () => {
    expect(completenessBands([{ at: "2026-11-30T03:00:00Z", complete: 74, partial: 26 }])).toEqual([
      { at: "2026-11-30T03:00:00Z", total: 100, completeShare: 0.74, partialShare: 0.26 },
    ])
    expect(completenessBands([{ at: "2026-11-30T03:00:00Z", complete: 0, partial: 0 }])[0]).toMatchObject({
      completeShare: 0,
      partialShare: 0,
    })
  })

  it("takes the latest erasure and its per-store rows", () => {
    const job = latestErasureJob(deletions())
    expect(job?.id).toBe("7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f")
    expect(storeReceiptRows(job).map((row) => [row.store, row.state, row.stateTone])).toEqual([
      ["postgres", "verified absent", "ok"],
      ["objectstore", "verified absent", "ok"],
      ["clickhouse", "failed", "crit"],
    ])
    expect(latestErasureJob(null)).toBeNull()
    expect(storeReceiptRows(null)).toEqual([])
  })
})

/**
 * The attention panel's empty list.
 *
 * "Nothing needs a person in this window" is a claim about the whole window. The
 * panel used to make it as soon as *either* read returned, so a failed deletion
 * read, a read still in flight, or a text query hiding every row all produced the
 * same reassuring sentence.
 */
describe("the empty attention list", () => {
  function state(input: Partial<Parameters<typeof evidenceAttentionState>[0]> = {}) {
    return evidenceAttentionState({
      total: 0,
      visible: 0,
      summaryRead: true,
      deletionsRead: true,
      loading: false,
      ...input,
    })
  }

  it("claims nothing needs a person only when both reads returned nothing", () => {
    expect(state()).toEqual({ kind: "attention-free" })
    expect(evidenceAttentionMessage(state())).toBe(EVIDENCE_ATTENTION_NOTHING)
  })

  it("says a read did not return instead of claiming an empty window", () => {
    const missingDeletions = state({ deletionsRead: false })
    expect(missingDeletions).toEqual({ kind: "unread", reads: ["deletion record"] })
    expect(evidenceAttentionMessage(missingDeletions)).toBe(
      "The deletion record did not return, so no row is claimed.",
    )

    const missingSummary = state({ summaryRead: false })
    expect(missingSummary).toEqual({ kind: "unread", reads: ["delivery summary"] })
    expect(evidenceAttentionMessage(missingSummary)).toBe(
      "The delivery summary did not return, so no row is claimed.",
    )

    const missingBoth = state({ summaryRead: false, deletionsRead: false })
    expect(missingBoth).toEqual({ kind: "unread", reads: ["delivery summary", "deletion record"] })
    expect(evidenceAttentionMessage(missingBoth)).toBe(
      "The delivery summary and the deletion record did not return, so no row is claimed.",
    )
  })

  it("says a read is still in flight instead of claiming an empty window", () => {
    const pending = state({ loading: true, summaryRead: false, deletionsRead: false })
    expect(pending).toEqual({ kind: "pending" })
    expect(evidenceAttentionMessage(pending)).toBe("A read is still in flight, so no row is claimed.")
  })

  it("counts the rows a filter hides, and does not claim the window is clear", () => {
    // A reader's text query narrowed four derived rows to none. The old copy read
    // "nothing needs a person in this window" — the opposite of what happened.
    const hidden = state({ total: 4, visible: 0 })
    expect(hidden).toEqual({ kind: "hidden", hidden: 4 })
    expect(evidenceAttentionMessage(hidden)).toBe("4 hidden by your filter")
    expect(evidenceAttentionMessage(hidden)).not.toBe(EVIDENCE_ATTENTION_NOTHING)
  })

  it("leaves the sentence to the rows when there are rows", () => {
    expect(state({ total: 4, visible: 2 })).toEqual({ kind: "rows" })
    expect(evidenceAttentionMessage({ kind: "rows" })).toBeNull()
  })

  it("is derived from the page's own reads", () => {
    // The wiring the panel renders from: one read returned rows, the other has
    // not settled, so the list stays honest rather than free of attention.
    const items = buildEvidenceActionItems({ summary: summary(), deletions: deletions() })
    expect(items.length).toBeGreaterThan(0)
    expect(
      evidenceAttentionState({
        total: items.length,
        visible: filterEvidenceActions(items, { q: "nothing-matches-this", view: "needs_action" }).length,
        summaryRead: true,
        deletionsRead: true,
        loading: false,
      }),
    ).toEqual({ kind: "hidden", hidden: items.length })
  })
})
