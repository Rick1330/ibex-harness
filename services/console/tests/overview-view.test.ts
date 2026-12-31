import { describe, expect, it } from "vitest"

import { foldLatencySeries } from "../app/lib/latency-series"
import {
  OVERVIEW_RUNS_LIMIT,
  buildOverviewAttention,
  buildOverviewSources,
  latestReportedLatencyPoint,
  latencyBucketIsCurrent,
  overviewCaptureBands,
  overviewChartBucketLabel,
  overviewChartRows,
  overviewKpis,
  overviewLatency,
  overviewRunRows,
  overviewStaleness,
  overviewVerdict,
  percentile,
  seriesCoverage,
  seriesSpanLabel,
} from "../app/lib/overview-view"
import { foldRunSeries } from "../app/lib/run-series"
import type { OperatorTimeseries } from "../shared/operator/contracts"
import type {
  PublicOperatorContext,
  PublicOperatorOverview,
  PublicOperatorTrace,
  PublicOperatorTraceList,
  PublicPlatformHealth,
} from "../shared/operator/public"

/** The Overview reads live data, so every age here is measured against a clock the test owns. */
const NOW = Date.parse("2026-10-30T15:12:00Z")
const FRESH = "2026-10-30T15:11:40Z"
const STALE = "2026-10-30T14:00:00Z"

function health(overrides: Partial<PublicPlatformHealth> = {}): PublicPlatformHealth {
  return {
    dependency_health: { postgres: "ok", redis: "ok" },
    last_backup_at: "2026-10-29T02:00:00Z",
    last_restore_drill: { completed_at: "2026-10-20T03:00:00Z", duration_seconds: 1_440 },
    retention_horizon_days: 90,
    ingestion_lag_seconds: 3,
    dlq_depth: 0,
    degraded_mode: false,
    outbox_max_aggregate_seq: 41,
    deploy_image_digest: "sha256:1f2c3d",
    observed_at: FRESH,
    ...overrides,
  }
}

function trace(overrides: Partial<PublicOperatorTrace> = {}): PublicOperatorTrace {
  return {
    trace_id: "trace-a",
    run_id: "11111111-1111-4111-8111-111111111111",
    request_id: "request-a",
    agent_id: null,
    session_id: null,
    checkpoint_id: null,
    status: "ok",
    error_code: null,
    started_at: "2026-10-30T15:10:00Z",
    ended_at: "2026-10-30T15:10:01Z",
    duration_ms: 1_000,
    evidence: {
      schema_version: "evidence.v1",
      capture_mode: "full",
      completeness: "complete",
      sample_decision: "kept",
      freshness: "fresh",
      retention: "unknown",
      source: "postgres.evidence_runs",
      source_watermark: "outbox:41",
      publication_state: "published",
      ingestion_lag_ms: 1_200,
      policy_version: "operator.trace-read.v1",
      observed_at: FRESH,
    },
    ...overrides,
  }
}

function list(items: PublicOperatorTrace[], overrides: Partial<PublicOperatorTraceList> = {}): PublicOperatorTraceList {
  return {
    schema_version: "operator.trace-list.v1",
    query_grammar_version: "operator.trace-query.v1",
    items,
    next_cursor: null,
    truncated: false,
    matched_count: null,
    returned_count: items.length,
    observed_at: FRESH,
    query_start: "2026-10-30T14:12:00Z",
    query_end: FRESH,
    limit: OVERVIEW_RUNS_LIMIT,
    ...overrides,
  }
}

function attention(
  healthValue: PublicPlatformHealth | null,
  traces: PublicOperatorTraceList | null,
  options: { healthFailed?: boolean; tracesFailed?: boolean } = {},
) {
  return buildOverviewAttention({
    health: healthValue,
    traces,
    staleness: overviewStaleness(healthValue?.observed_at ?? null, NOW),
    healthFailed: options.healthFailed ?? false,
    tracesFailed: options.tracesFailed ?? false,
  })
}

/** Three 1 h buckets ending at 15:00, so the window the label names is 3 h. */
function runsWindow(overrides: Partial<OperatorTimeseries> = {}): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "runs",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: "2026-10-30T12:00:00Z",
    to: "2026-10-30T15:00:00Z",
    observed_at: FRESH,
    series: [
      {
        key: "runs",
        label: "Runs",
        unit: "runs",
        bucket: "1h",
        covers_from: "2026-10-30T12:00:00Z",
        points: [
          { at: "2026-10-30T12:00:00Z", value: 10, n: 10, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 6, n: 6, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 4, n: 4, complete: false },
        ],
      },
      {
        key: "errors",
        label: "Errored",
        unit: "runs",
        bucket: "1h",
        covers_from: "2026-10-30T12:00:00Z",
        points: [
          { at: "2026-10-30T12:00:00Z", value: 1, n: 1, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 0, n: 0, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 2, n: 2, complete: false },
        ],
      },
    ],
    ...overrides,
  }
}

function latencyWindow(coversFrom: string = "2026-10-30T12:00:00Z"): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "latency",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: "2026-10-30T12:00:00Z",
    to: "2026-10-30T15:00:00Z",
    observed_at: FRESH,
    series: [
      {
        key: "latency_p50",
        label: "p50",
        unit: "ms",
        bucket: "1h",
        covers_from: coversFrom,
        points: [
          { at: "2026-10-30T12:00:00Z", value: 400, n: 4, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 500, n: 4, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 600, n: 4, complete: true },
        ],
      },
      {
        key: "latency_p95",
        label: "p95",
        unit: "ms",
        bucket: "1h",
        covers_from: coversFrom,
        points: [
          { at: "2026-10-30T12:00:00Z", value: 1_000, n: 4, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 3_000, n: 4, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 2_500, n: 4, complete: true },
        ],
      },
    ],
  }
}

/**
 * A window that closes at noon but whose newest latency reading is 03:00: the
 * API omits percentile buckets with no observations, so the newest reading is
 * not necessarily the current bucket.
 */
function staleLatencyWindow(): OperatorTimeseries {
  const window = latencyWindow()
  return {
    ...window,
    from: "2026-10-30T00:00:00Z",
    to: "2026-10-30T12:00:00Z",
    series: window.series.map((entry) => ({
      ...entry,
      covers_from: "2026-10-30T00:00:00Z",
      points: [
        {
          at: "2026-10-30T03:00:00Z",
          value: entry.key === "latency_p50" ? 400 : 2_000,
          n: 4,
          complete: true,
        },
      ],
    })),
  }
}

/** A 30-day window: a 1d bucket needs its date, since every reading starts at 00:00. */
function longLatencyWindow(): OperatorTimeseries {
  const window = latencyWindow()
  return {
    ...window,
    bucket: "1d",
    from: "2026-10-01T00:00:00Z",
    to: "2026-10-31T00:00:00Z",
    series: window.series.map((entry) => ({
      ...entry,
      bucket: "1d",
      covers_from: "2026-10-01T00:00:00Z",
      points: [
        {
          at: "2026-10-20T00:00:00Z",
          value: entry.key === "latency_p50" ? 400 : 2_000,
          n: 4,
          complete: true,
        },
      ],
    })),
  }
}

function kpi(rows: ReturnType<typeof overviewKpis>, id: string) {
  return rows.find((row) => row.id === id)
}

describe("overview attention", () => {
  it("raises no finding when every reported field is in order", () => {
    expect(attention(health(), list([trace()]))).toEqual([])
  })

  it("maps dependency status onto the product severity vocabulary and orders by it", () => {
    const rows = attention(
      health({ dependency_health: { auth_grpc: "ok", redis: "degraded", postgres: "unavailable" } }),
      null,
    )
    expect(rows.map((row) => [row.severity, row.id])).toEqual([
      ["critical", "dependency:postgres"],
      ["warning", "dependency:redis"],
    ])
    expect(rows[0]?.title).toBe("Postgres reported unavailable")
    expect(rows[0]?.link?.href).toBe("/platform")
  })

  it("reports degraded mode and dead-letter depth separately from the checks", () => {
    const rows = attention(health({ degraded_mode: true, dlq_depth: 2 }), null)
    const ids = rows.map((row) => row.id)
    expect(ids).toContain("degraded-mode")
    expect(ids).toContain("dlq")
    expect(rows.find((row) => row.id === "dlq")?.link?.href).toBe("/platform?tab=pipeline")
  })

  it("groups fields the snapshot returned as null instead of filling them in", () => {
    const rows = attention(
      health({ last_backup_at: null, last_restore_drill: null, deploy_image_digest: null, outbox_max_aggregate_seq: null }),
      null,
    )
    const row = rows.find((entry) => entry.id === "recovery-unrecorded")
    expect(row?.severity).toBe("info")
    expect(row?.title).toBe(
      "Recovery and chain evidence not recorded: last backup, restore drill, deployed image digest, outbox watermark",
    )
  })

  it("scopes every run finding to the page that was read, never the organization", () => {
    const failing = trace({
      run_id: "22222222-2222-4222-8222-222222222222",
      trace_id: "trace-b",
      status: "error",
      evidence: {
        ...trace().evidence,
        completeness: "partial",
        publication_state: "failed",
      },
    })
    const rows = attention(health(), list([trace(), failing]))
    const titles = rows.map((row) => row.title)
    expect(titles).toContain("1 of 2 runs on this page reported an error")
    expect(titles).toContain("1 of 2 runs on this page have a broken evidence publication")
    expect(titles).toContain("1 of 2 runs on this page recorded an incomplete record")
    expect(rows.find((row) => row.id === "runs-failed")?.link?.href).toBe("/explore?status=error")
  })

  it("says a page is a page only when the source reports no matched total", () => {
    const truncated = list([trace()], { truncated: true, matched_count: 12 })
    expect(attention(health(), truncated).map((row) => row.id)).not.toContain("runs-scope")
    expect(attention(health(), list([trace()], { truncated: true })).map((row) => row.id)).toContain("runs-scope")
  })

  it("marks a stale snapshot as a finding without inventing a newer one", () => {
    const rows = buildOverviewAttention({
      health: health({ observed_at: STALE }),
      traces: null,
      staleness: overviewStaleness(STALE, NOW),
      healthFailed: false,
      tracesFailed: false,
    })
    expect(rows.map((row) => row.id)).toContain("stale-snapshot")
    expect(rows.find((row) => row.id === "stale-snapshot")?.severity).toBe("warning")
  })

  it("counts an unread source as a finding rather than a clean report", () => {
    const rows = attention(null, null, { healthFailed: true, tracesFailed: true })
    expect(rows.map((row) => row.id).sort()).toEqual(["health-unread", "traces-unread"])
  })
})

describe("overview verdict and figures", () => {
  const flags = {
    hasOverview: true,
    hasHealth: true,
    hasTraces: true,
    authIssue: false,
    loading: false,
  }

  function verdict(
    overrides: Partial<typeof flags>,
    issues: ReturnType<typeof buildOverviewAttention>,
    healthValue: PublicPlatformHealth | null = health(),
  ) {
    return overviewVerdict({
      flags: { ...flags, ...overrides },
      issues,
      health: healthValue,
      staleness: overviewStaleness(FRESH, NOW),
    })
  }

  it("stays open instead of assuming healthy while health is unread", () => {
    const result = verdict({ hasHealth: false }, [])
    expect(result.tone).toBe("muted")
    expect(result.caveat).toBe("Verdict stays open")
  })

  it("reports an unreported snapshot without substituting a sample organization", () => {
    const result = verdict({ hasOverview: false }, [])
    expect(result.tone).toBe("warning")
    expect(result.text).toBe("Organization snapshot unavailable.")
  })

  it("calls a clean read an observation, not a certification", () => {
    const result = verdict({}, [])
    expect(result.tone).toBe("ok")
    expect(result.caveat).toBe("Observation, not certification")
    expect(result.text).toContain("2 dependencies")
  })

  it("keeps every figure unreported when a source did not resolve", () => {
    const kpis = overviewKpis({ overview: null, health: null, traces: null })
    expect(kpis.map((kpi) => kpi.label)).toEqual([
      "Runs",
      "Error rate",
      "p95 latency",
      "Complete capture",
      "Ingestion lag",
      "Active users",
    ])
    expect(kpis.every((kpi) => kpi.value === "Not reported" || kpi.value === "Not recorded")).toBe(true)
    expect(kpis.every((kpi) => kpi.delta === null)).toBe(true)
  })

  it("counts only the rows the list itself reported, and says so", () => {
    const snapshot = {
      schema_version: "operator.overview.v1",
      org_name: "Northwind",
      org_slug: "org_demo_42",
      org_status: "active",
      counts: { active_users: 4, agents: 9, active_agents: 6 },
      observed_at: FRESH,
      completeness: "complete",
    } satisfies PublicOperatorOverview
    const failing = trace({
      run_id: "22222222-2222-4222-8222-222222222222",
      trace_id: "trace-b",
      status: "error",
      duration_ms: 3_000,
      evidence: { ...trace().evidence, completeness: "partial", publication_state: "failed" },
    })
    const kpis = overviewKpis({
      overview: snapshot,
      health: health({ ingestion_lag_seconds: 12 }),
      traces: list([trace(), failing], { matched_count: 40 }),
    })
    const byId = Object.fromEntries(kpis.map((kpi) => [kpi.id, kpi]))

    expect(byId.runs?.value).toBe("40")
    expect(byId.runs?.label).toBe("Runs, matched")
    expect(byId.runs?.detail).toBe("2 rows read · 40 matched")
    expect(byId["error-rate"]?.value).toBe("50.0%")
    expect(byId["error-rate"]?.detail).toBe("1 of 2 rows read reported an error")
    expect(byId["p95-latency"]?.value).toBe("3.00 s")
    expect(byId["p95-latency"]?.detail).toContain("p95 of 2 durations read")
    expect(byId.capture?.value).toBe("50.0%")
    expect(byId["ingestion-lag"]?.value).toBe("12 s")
    expect(byId["active-users"]?.value).toBe("4")
    expect(byId["active-users"]?.detail).toBe("6 of 9 agents active")
  })

  it("says a page is a page when the list reports no matched total", () => {
    const kpis = overviewKpis({ overview: null, health: null, traces: list([trace()]) })
    expect(kpis[0]?.value).toBe("1")
    expect(kpis[0]?.label).toBe("Runs, rows on page")
    expect(kpis[0]?.detail).toBe("1 row read · no matched total reported")
  })

  it("derives the three window figures from the series the chart plots", () => {
    const kpis = overviewKpis({
      overview: null,
      health: null,
      traces: list([trace()]),
      series: foldRunSeries(runsWindow()),
      latencySeries: foldLatencySeries(latencyWindow()),
    })

    expect(kpi(kpis, "runs")).toMatchObject({
      label: "Runs, 3 h",
      value: "20",
      detail: "20 runs summed across 3 1h buckets",
      source: "operator.timeseries.read.v1",
    })
    expect(kpi(kpis, "error-rate")).toMatchObject({
      label: "Error rate",
      value: "15.0%",
      detail: "3 errors across 20 runs in the window",
      source: "operator.timeseries.read.v1",
      tone: "warning",
    })
    expect(kpi(kpis, "p95-latency")).toMatchObject({
      label: "p95 latency, last 1h",
      value: "2.50 s",
      source: "operator.timeseries.read.v1",
    })
    expect(kpi(kpis, "p95-latency")?.detail).toContain("a bucket p95, not a window p95")
  })

  it("reports 0.0% rather than refusing when the window holds no run", () => {
    const empty = runsWindow({
      series: [
        {
          key: "runs",
          label: "Runs",
          unit: "runs",
          bucket: "1h",
          covers_from: "2026-10-30T12:00:00Z",
          points: [{ at: "2026-10-30T12:00:00Z", value: 0, n: 0, complete: true }],
        },
        {
          key: "errors",
          label: "Errored",
          unit: "runs",
          bucket: "1h",
          covers_from: "2026-10-30T12:00:00Z",
          points: [{ at: "2026-10-30T12:00:00Z", value: 0, n: 0, complete: true }],
        },
      ],
    })
    const kpis = overviewKpis({ overview: null, health: null, traces: list([trace()]), series: foldRunSeries(empty) })

    expect(kpi(kpis, "runs")?.value).toBe("0")
    expect(kpi(kpis, "error-rate")?.value).toBe("0.0%")
    expect(kpi(kpis, "error-rate")?.tone).toBe("default")
  })

  it("names the covered span when retention cuts the window start", () => {
    /* The API omitted the 12:00 bucket, so every returned bucket is covered
       and "a bucket is uncovered" alone would miss the cut. */
    const cut = runsWindow({
      series: runsWindow().series.map((entry) => ({
        ...entry,
        covers_from: "2026-10-30T13:00:00Z",
        points: entry.points.slice(1),
      })),
    })
    const folded = foldRunSeries(cut)

    expect(seriesCoverage(folded)).toEqual({ covered: "2 h", window: "3 h" })
    expect(seriesCoverage(foldRunSeries(runsWindow()))).toBeNull()

    const kpis = overviewKpis({ overview: null, health: null, traces: null, series: folded })
    expect(kpi(kpis, "runs")).toMatchObject({
      label: "Runs, 2 h of 3 h",
      value: "10",
      detail: "10 runs summed across 2 1h buckets",
      source: "operator.timeseries.read.v1",
    })
    expect(kpi(kpis, "error-rate")).toMatchObject({
      label: "Error rate, 2 h of 3 h",
      value: "20.0%",
      detail: "2 errors across 10 runs in the covered 2 h",
      source: "operator.timeseries.read.v1",
    })
  })

  it("prints a window total only when the window held a covered bucket", () => {
    const covered = overviewKpis({ overview: null, health: null, traces: null, series: foldRunSeries(runsWindow()) })
    expect(kpi(covered, "runs")).toMatchObject({
      label: "Runs, 3 h",
      value: "20",
      source: "operator.timeseries.read.v1",
    })

    /* Retention begins after every bucket: the fold is all zeroes and all gaps. */
    const beforeRetention = runsWindow({
      series: runsWindow().series.map((entry) => ({ ...entry, covers_from: "2026-10-30T15:00:00Z" })),
    })
    const folded = foldRunSeries(beforeRetention)
    expect(folded.buckets.every((bucket) => !bucket.covered)).toBe(true)
    expect(folded.totals).toEqual({ ok: 0, error: 0, total: 0 })

    const withRows = overviewKpis({ overview: null, health: null, traces: list([trace()]), series: folded })
    expect(kpi(withRows, "runs")).toMatchObject({
      label: "Runs, rows on page",
      value: "1",
      source: "operator.trace-list.v1",
    })
    expect(kpi(withRows, "runs")?.detail).toBe("1 row read · no matched total reported")
    expect(kpi(withRows, "error-rate")).toMatchObject({ label: "Error rate, rows on page", value: "0.0%" })

    const withoutRows = overviewKpis({ overview: null, health: null, traces: null, series: folded })
    expect(kpi(withoutRows, "runs")).toMatchObject({ label: "Runs", value: "Not reported" })
    expect(kpi(withoutRows, "error-rate")).toMatchObject({ label: "Error rate", value: "Not reported" })
  })

  it("labels the page-row fallback when the series did not resolve", () => {
    const kpis = overviewKpis({ overview: null, health: null, traces: list([trace()]) })

    expect(kpis.slice(0, 3).map((row) => row.label)).toEqual([
      "Runs, rows on page",
      "Error rate, rows on page",
      "p95 latency, rows on page",
    ])
    expect(kpis.slice(0, 3).every((row) => row.source === "operator.trace-list.v1")).toBe(true)
  })

  it("names the window the response reported and skips a bucket before retention", () => {
    expect(seriesSpanLabel({ from: "2026-10-29T15:00:00Z", to: "2026-10-30T15:00:00Z" })).toBe("24 h")
    expect(seriesSpanLabel({ from: "2026-10-30T14:30:00Z", to: "2026-10-30T15:00:00Z" })).toBe("30 m")

    const folded = foldLatencySeries(latencyWindow("2026-10-30T13:00:00Z"))
    expect(folded.points.map((point) => point.covered)).toEqual([false, true, true])
    expect(latestReportedLatencyPoint(folded)?.at).toBe("2026-10-30T14:00:00Z")

    const kpis = overviewKpis({ overview: null, health: null, traces: null, latencySeries: folded })
    expect(kpi(kpis, "p95-latency")?.value).toBe("2.50 s")
  })

  it("names the latest reported bucket instead of calling an old reading current", () => {
    const current = foldLatencySeries(latencyWindow())
    expect(latencyBucketIsCurrent(current, latestReportedLatencyPoint(current))).toBe(true)
    expect(kpi(overviewKpis({ overview: null, health: null, traces: null, latencySeries: current }), "p95-latency")?.label).toBe(
      "p95 latency, last 1h",
    )

    const stale = foldLatencySeries(staleLatencyWindow())
    const point = latestReportedLatencyPoint(stale)
    expect(point?.at).toBe("2026-10-30T03:00:00Z")
    expect(latencyBucketIsCurrent(stale, point)).toBe(false)

    const row = kpi(overviewKpis({ overview: null, health: null, traces: null, latencySeries: stale }), "p95-latency")
    expect(row?.label).toBe("p95 latency, 03:00 UTC")
    expect(row?.detail).toContain("the latest bucket that reported")
    expect(row?.detail).toContain("starting 2026-10-30T03:00:00Z")

    // A 1d bucket needs its date: every reading starts at 00:00.
    const month = foldLatencySeries(longLatencyWindow())
    expect(kpi(overviewKpis({ overview: null, health: null, traces: null, latencySeries: month }), "p95-latency")?.label).toBe(
      "p95 latency, 20 Oct 00:00 UTC",
    )
  })

  it("computes nearest-rank percentiles and refuses an empty set", () => {
    expect(percentile([], 95)).toBeNull()
    expect(percentile([4_000, 1_000, 3_000, 2_000], 50)).toBe(2_000)
    expect(percentile([4_000, 1_000, 3_000, 2_000], 95)).toBe(4_000)
    expect(percentile([10], 95)).toBe(10)
  })

  it("bins reported durations only, so a run with no endpoint is not a zero", () => {
    const latency = overviewLatency(list([trace({ duration_ms: null }), trace({ duration_ms: 1_000 })]), 4)
    expect(latency.count).toBe(1)
    expect(latency.p50).toBe(1_000)
    expect(latency.counts.reduce((sum, count) => sum + count, 0)).toBe(1)
    expect(overviewLatency(null).p95).toBeNull()
  })

  it("folds every contract capture code into a band instead of dropping it", () => {
    const codes = ["complete", "partial", "sampled", "late", "redacted", "expired", "deleted", "simulated"] as const
    const rows = codes.map((completeness, index) =>
      trace({ run_id: `00000000-0000-4000-8000-00000000000${index}`, evidence: { ...trace().evidence, completeness } }),
    )
    const bands = overviewCaptureBands(list(rows))
    const byId = Object.fromEntries(bands.map((band) => [band.id, band]))
    expect(byId.complete?.count).toBe(1)
    expect(byId.other?.count).toBe(3)
    expect(byId.other?.codes).toEqual(["expired", "deleted", "simulated"])
    expect(bands.reduce((sum, band) => sum + band.count, 0)).toBe(rows.length)
    expect(byId.complete?.share).toBeCloseTo(12.5)
  })

  it("joins an agent name and keeps the id when the agent is outside the page", () => {
    const withAgent = trace({ agent_id: "agent-1" })
    const withoutAgent = trace({ run_id: "33333333-3333-4333-8333-333333333333", trace_id: "trace-c", agent_id: "agent-2" })
    const rows = overviewRunRows(list([withAgent, withoutAgent]), [{ id: "agent-1", name: "Support Concierge" }])
    expect(rows[0]?.agentName).toBe("Support Concierge")
    expect(rows[1]?.agentName).toBeNull()
    expect(rows[1]?.agentId).toBe("agent-2")
    expect(rows[0]?.durationLabel).toBe("1.00 s")
    expect(rows[0]?.evidenceTone).toBe("ok")
  })
})

describe("overview sources", () => {
  function sources(overrides: Partial<Parameters<typeof buildOverviewSources>[0]> = {}) {
    return buildOverviewSources({
      context: {
        schema_version: "operator.context.v1",
        org_name: "Northwind",
        org_slug: "org_demo_42",
        org_status: "active",
        observed_at: FRESH,
        role: "admin",
      } satisfies PublicOperatorContext,
      overview: null,
      health: health(),
      traces: null,
      agents: [],
      healthFailed: false,
      tracesFailed: false,
      agentsFailed: false,
      loading: false,
      ...overrides,
    })
  }

  it("reports each source's own state instead of the page's best guess", () => {
    const rows = sources({ overview: null })
    expect(rows.map((row) => [row.id, row.state])).toEqual([
      ["context", "ok"],
      ["overview", "missing"],
      ["health", "ok"],
      ["traces", "missing"],
      ["agents", "missing"],
    ])
  })

  it("keeps an empty dependency report from reading as healthy", () => {
    const rows = sources({ health: health({ dependency_health: {} }), overview: null })
    const healthRow = rows.find((row) => row.id === "health")
    expect(healthRow?.state).toBe("ok")
    expect(healthRow?.detail).toBe("The snapshot resolved but reported no dependency checks. An empty report is not a healthy report.")
  })

  it("shows a source that is still being read as pending", () => {
    const rows = sources({ loading: true })
    expect(rows.find((row) => row.id === "overview")?.state).toBe("pending")
  })

  it("declares the agent join and what it can see", () => {
    const rows = sources({
      agents: [
        {
          id: "agent-1",
          slug: "support-concierge",
          name: "Support Concierge",
          description: null,
          status: "active",
          default_provider: null,
          default_model: null,
          tags: [],
          total_sessions: 0,
          total_memories: 0,
          total_tokens_used: 0,
          last_active_at: null,
          created_at: FRESH,
          updated_at: FRESH,
        },
      ],
    })
    const row = rows.find((entry) => entry.id === "agents")
    expect(row?.state).toBe("ok")
    expect(row?.contract).toBe("operator.agents.v1")
    expect(row?.detail).toContain("1 agents on one page")
  })
})

describe("overview chart data rows", () => {
  it("maps run buckets to rows and labels tables with the response bucket", () => {
    const folded = foldRunSeries(runsWindow())
    const rows = overviewChartRows(folded)
    expect(rows).toHaveLength(3)
    expect(rows[0]).toMatchObject({
      at: "2026-10-30T12:00:00Z",
      runs: 10,
      errors: 1,
      gap: false,
      status: "complete",
    })
    expect(rows[2]).toMatchObject({ runs: 4, errors: 2, status: "partial" })
    expect(rows[0]?.atLabel).toContain("30 Oct 2026")
    expect(overviewChartBucketLabel(runsWindow())).toBe("1h buckets")
    expect(overviewChartBucketLabel(latencyWindow())).toBe("1h buckets")
    expect(overviewChartBucketLabel(runsWindow({ bucket: "1d" }))).toBe("1d buckets")
  })

  it("marks pre-retention buckets as gaps with null values rather than zero runs", () => {
    const source = runsWindow()
    const cut = {
      ...source,
      series: source.series.map((entry) => ({ ...entry, covers_from: "2026-10-30T13:00:00Z" })),
    }
    const rows = overviewChartRows(foldRunSeries(cut))
    expect(rows[0]).toMatchObject({ gap: true, runs: null, errors: null, status: "gap" })
    expect(rows[1]).toMatchObject({ gap: false, runs: 6, errors: 0, status: "complete" })
  })

  it("never invents a latency row for an omitted percentile point", () => {
    const source = latencyWindow()
    const missingTail = {
      ...source,
      series: source.series.map((entry) =>
        entry.key === "latency_p95"
          ? { ...entry, points: entry.points.filter((point) => point.at !== "2026-10-30T13:00:00Z") }
          : entry,
      ),
    }
    const rows = overviewChartRows(foldLatencySeries(missingTail))
    expect(rows.map((row) => row.at)).toEqual(["2026-10-30T12:00:00Z", "2026-10-30T14:00:00Z"])
    expect(rows.map((row) => [row.p50, row.p95])).toEqual([
      [400, 1_000],
      [600, 2_500],
    ])
    expect(overviewChartRows(null)).toEqual([])
  })

  it("marks a latency point before retention as a gap with null percentiles", () => {
    const rows = overviewChartRows(foldLatencySeries(latencyWindow("2026-10-30T13:00:00Z")))
    expect(rows[0]).toMatchObject({ gap: true, p50: null, p95: null, status: "gap" })
    expect(rows[1]).toMatchObject({ gap: false, p50: 500, p95: 3_000, status: "complete" })
  })
})
