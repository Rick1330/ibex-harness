import { describe, expect, it } from "vitest"

import { OperatorEvidenceSummarySchema } from "../shared/operator/contracts"
import {
  DELIVERIES_VIEW_DEFAULT,
  deliveriesKpis,
  deliveriesUnacceptableReason,
  deliveriesVerdict,
  deliveryFacets,
  filterDeliveryRows,
  formatBackoff,
  parseDeliveriesView,
  serializeDeliveriesView,
  toDeliveryRows,
} from "../app/lib/evidence-deliveries"
import { parseProposedEvidenceFixtures, proposedDeliveriesFixture } from "../app/lib/evidence-content"

const summary = OperatorEvidenceSummarySchema.parse({
  schema_version: "operator.evidence.summary.v1",
  range: "24h",
  window_start: "2026-11-29T12:00:00Z",
  window_end: "2026-11-30T12:00:00Z",
  observed_at: "2026-11-30T12:00:05Z",
  runs_total: 1184,
  capture_complete_runs: 1089,
  completeness: { complete: 1089, partial: 38, sampled: 20, late: 12, redacted: 10, expired: 6, deleted: 5, simulated: 4 },
  statuses: { ok: 1150, error: 34 },
  last_run_at: "2026-11-30T11:58:00Z",
  delivery: { pending: 6, in_flight: 2, delivered: 1170, failed: 4, poison: 2 },
  oldest_unsettled_at: "2026-11-30T11:02:00Z",
  last_delivered_at: "2026-11-30T11:59:00Z",
  capture_policy: { mode: "full", agent_overrides: 2 },
  legal_hold: { active: false, since: null },
})

const rows = toDeliveryRows(proposedDeliveriesFixture.rows)

describe("deliveries view codec", () => {
  it("defaults to the rows that need action", () => {
    expect(parseDeliveriesView({})).toEqual(DELIVERIES_VIEW_DEFAULT)
    expect(DELIVERIES_VIEW_DEFAULT.state).toBe("needs_action")
  })

  it("round-trips a state filter and a query", () => {
    const state = { range: "30d" as const, state: "poison" as const, q: "schema" }
    expect(parseDeliveriesView(Object.fromEntries(serializeDeliveriesView(state)))).toEqual(state)
  })

  it("accepts the state link the Evidence page generates", () => {
    expect(parseDeliveriesView({ state: "poison" }).state).toBe("poison")
    expect(parseDeliveriesView({ state: "failed" }).state).toBe("failed")
    expect(parseDeliveriesView({ state: "pending" }).state).toBe("pending")
  })

  it("refuses an unknown field or state", () => {
    expect(deliveriesUnacceptableReason({ destination: "clickhouse" })).toBe("unknown field “destination”")
    expect(deliveriesUnacceptableReason({ state: "stuck" })).toBe("unknown delivery state “stuck”")
    expect(() => parseDeliveriesView({ state: "stuck" }, true)).toThrow()
  })
})

describe("deliveries figures", () => {
  it("counts the five contract states, not a derived split", () => {
    expect(deliveriesKpis(summary).map((kpi) => [kpi.label, kpi.value])).toEqual([
      ["Pending", "6"],
      ["In flight", "2"],
      ["Retrying", "4"],
      ["Dead-lettered", "2"],
      ["Delivered", "1,170"],
    ])
    expect(deliveriesKpis(null)).toEqual([])
  })

  it("says how many did not settle, and what that means", () => {
    const verdict = deliveriesVerdict({ summary, loading: false, authIssue: false, failed: false })
    expect(verdict.tone).toBe("attention")
    expect(verdict.title).toBe("14 deliveries did not settle.")
    expect(verdict.body).toContain("dead-lettered")
  })

  it("is healthy with nothing unsettled, and never claims a read that failed", () => {
    expect(
      deliveriesVerdict({
        summary: OperatorEvidenceSummarySchema.parse({
          ...summary,
          delivery: { pending: 0, in_flight: 0, delivered: 10, failed: 0, poison: 0 },
        }),
        loading: false,
        authIssue: false,
        failed: false,
      }).tone,
    ).toBe("healthy")
    expect(deliveriesVerdict({ summary: null, loading: false, authIssue: false, failed: true }).title).toBe(
      "Delivery counts unavailable",
    )
  })
})

describe("delivery rows", () => {
  it("filters the proposed rows by named set and by text", () => {
    expect(filterDeliveryRows(rows, { range: "24h", state: "needs_action", q: "" })).toHaveLength(5)
    expect(filterDeliveryRows(rows, { range: "24h", state: "poison", q: "" }).map((row) => row.runId)).toEqual([
      "5e1a7c39",
      "20f6c1e9",
    ])
    expect(filterDeliveryRows(rows, { range: "24h", state: "all", q: "clickhouse.turns" })).toHaveLength(3)
    expect(filterDeliveryRows(rows, { range: "24h", state: "delivered", q: "" })).toHaveLength(3)
  })

  it("keeps the attempt history the detail panel renders", () => {
    const poison = rows[0]!
    expect(poison.attemptCount).toBe(3)
    expect(poison.attempts.map((attempt) => attempt.result)).toEqual([
      "schema mismatch: unknown column",
      "schema mismatch: unknown column",
      "schema mismatch, moved to poison queue",
    ])
    expect(poison.lastAttemptAt).toBe("2026-11-30T11:48:32Z")
  })

  it("formats the retry backoff", () => {
    expect(formatBackoff(8)).toBe("8 s")
    expect(formatBackoff(300)).toBe("5 min")
    expect(formatBackoff(null)).toBeNull()
  })

  it("counts the facets over the proposed rows", () => {
    const facets = deliveryFacets(rows, { state: "needs_action" })
    expect(facets.map((facet) => facet.field)).toEqual(["state", "destination"])
    expect(facets[0]?.values.find((value) => value.value === "poison")).toMatchObject({ count: 2, selected: true })
    expect(facets[1]?.values.map((value) => value.value)).toEqual(["clickhouse.runs", "clickhouse.turns"])
  })

  it("parses every proposed fixture against its contract", () => {
    const parsed = parseProposedEvidenceFixtures()
    expect(parsed.deliveries.rows).toHaveLength(8)
    expect(parsed.deliveries.total).toBe(1184)
    expect(parsed.completeness.points).toHaveLength(30)
    expect(parsed.erasureDetails[0]?.job_id).toBe("7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f")
  })
})
