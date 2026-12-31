import type {
  PublicOperatorAgent,
  PublicOperatorContext,
  PublicOperatorOverview,
  PublicOperatorTrace,
  PublicOperatorTraceList,
  PublicPlatformHealth,
} from "~~/shared/operator/public"
import {
  platformDependencyCounts,
  platformDependencyEntries,
  platformDependencyName,
  platformDependencyStatusLabel,
  PLATFORM_STALE_AFTER_SECONDS,
} from "@/lib/platform-readiness"
import { GOVERN_SEVERITY_ORDER, severityForDependency, type GovernSeverity } from "@/lib/govern-severity"
import { exploreAttention } from "@/lib/explore-view"
import type { LatencyPoint, LatencySeries } from "@/lib/latency-series"
import { bucketWidthMs, closingBucketStart } from "@/lib/latency-geometry"
import type { RunSeries, RunSeriesBucket } from "@/lib/run-series"
import { startsBeforeRetention } from "@/lib/retention"
import { formatDuration } from "@/lib/format"
import { liveStaleness } from "@/lib/live-format"
import {
  formatGovernClock,
  formatGovernNumber,
  formatGovernPercent,
  formatGovernShortDate,
  formatGovernStamp,
  formatGovernStampSeconds,
} from "@/lib/govern-format"

/**
 * View model for the Overview surface.
 *
 * Overview is one of two live surfaces, so every value here is derived from a field that
 * `operator.overview.v1`, `operator.platform.health.v1` or `operator.trace-list.v1` actually
 * returned. A figure with no field behind it stays unreported; it is never estimated, and an
 * attention row is only raised for a state the platform itself recorded.
 */

/** The five newest rows the landing page reads. Anything wider is Explore's job. */
export const OVERVIEW_RUNS_LIMIT = 5

export const OVERVIEW_CONTRACT =
  "operator.overview.v1 + operator.platform.health.v1 + operator.timeseries.read.v1"

export const OVERVIEW_TRACE_CONTRACT = "operator.trace-list.v1"

/** The contract behind the two charts and the three figures derived from them. */
export const OVERVIEW_SERIES_CONTRACT = "operator.timeseries.read.v1"

export type OverviewSourceId = "context" | "overview" | "health" | "traces" | "agents"
export type OverviewSourceState = "ok" | "degraded" | "missing" | "pending"

export type OverviewSourceRow = {
  id: OverviewSourceId
  label: string
  contract: string
  state: OverviewSourceState
  observedAt: string | null
  /** What on this page would disappear if this source stopped resolving. */
  feeds: string
  detail: string
}

export const OVERVIEW_SOURCE_STATE_LABELS: Record<OverviewSourceState, string> = {
  ok: "Read",
  degraded: "Partial",
  missing: "Not read",
  pending: "Reading",
}

export type OverviewAttentionRow = {
  id: string
  severity: GovernSeverity
  title: string
  detail: string
  /** The contract that produced the value, so the finding can be re-checked. */
  origin: string
  link: { label: string; href: string } | null
}

export type OverviewFlags = {
  hasOverview: boolean
  hasHealth: boolean
  hasTraces: boolean
  authIssue: boolean
  loading: boolean
}

export type OverviewStaleness = {
  ageSeconds: number | null
  stale: boolean
  label: string
  asSpan: string
}

const DEPENDENCY_HREF = "/platform"
const RUNS_HREF = "/explore"

function present(value: PublicPlatformHealth | null | undefined): PublicPlatformHealth | null {
  return value ?? null
}

function reported(value: string | null): string {
  return value ? formatGovernStamp(value) : "not recorded"
}

/** Relative age measured against the caller's clock, because this page reads live data. */
export function overviewStaleness(observedAt: string | null, nowMs: number | null): OverviewStaleness {
  return liveStaleness(observedAt, nowMs, PLATFORM_STALE_AFTER_SECONDS)
}

export function buildOverviewSources(input: {
  context: PublicOperatorContext | null
  overview: PublicOperatorOverview | null
  health: PublicPlatformHealth | null
  traces: PublicOperatorTraceList | null
  agents: PublicOperatorAgent[]
  healthFailed: boolean
  tracesFailed: boolean
  agentsFailed: boolean
  loading: boolean
}): OverviewSourceRow[] {
  const state = (resolved: boolean, failed: boolean): OverviewSourceState =>
    resolved ? "ok" : failed ? "degraded" : input.loading ? "pending" : "missing"

  return [
    {
      id: "context",
      label: "Session context",
      contract: "operator.context.v1",
      state: input.context ? "ok" : input.loading ? "pending" : "missing",
      observedAt: input.context?.observed_at ?? null,
      feeds: "Organization name, role and the provisional write-boundary statement in the header.",
      detail: input.context
        ? `Verified for ${input.context.org_slug} as ${input.context.role ?? "an unreported role"}.`
        : "The operator session was not verified, so no identity-dependent claim is made on this page.",
    },
    {
      id: "overview",
      label: "Organization snapshot",
      contract: "operator.overview.read.v1",
      state: state(Boolean(input.overview), false),
      observedAt: input.overview?.observed_at ?? null,
      feeds: "The active-user, agent and active-agent tiles.",
      detail: input.overview
        ? `Reported complete by the source: the contract only resolves with completeness="complete".`
        : "No organization counts were returned, so the tiles stay unreported rather than showing zero.",
    },
    {
      id: "health",
      label: "Platform health",
      contract: "operator.platform.health.v1",
      state: input.health ? (input.healthFailed ? "degraded" : "ok") : state(false, input.healthFailed),
      observedAt: input.health?.observed_at ?? null,
      feeds: "The dependency count, the verdict, and every platform attention row.",
      detail: input.health
        ? platformDependencyEntries(input.health).length
          ? "Current snapshot; history and SLOs are separate contracts and are not read here."
          : "The snapshot resolved but reported no dependency checks. An empty report is not a healthy report."
        : "Dependency health was not read, so the verdict stays open instead of assuming healthy.",
    },
    {
      id: "traces",
      label: "Run metadata",
      contract: OVERVIEW_TRACE_CONTRACT,
      state: input.traces ? (input.tracesFailed ? "degraded" : "ok") : state(false, input.tracesFailed),
      observedAt: input.traces?.observed_at ?? null,
      feeds: `The ${OVERVIEW_RUNS_LIMIT} rows on the Recent runs panel and the run-derived attention rows.`,
      detail: input.traces
        ? `${formatGovernNumber(input.traces.returned_count)} rows returned; a count of the organization is only claimed when the source reports a matched total.`
        : "Run metadata was not read, so the Recent runs panel has no rows to show.",
    },
    {
      id: "agents",
      label: "Agent names",
      contract: "operator.agents.v1",
      state: input.agents.length ? (input.agentsFailed ? "degraded" : "ok") : state(false, input.agentsFailed),
      observedAt: null,
      feeds: "The Agent column of Recent runs. A trace row carries an agent id and no name.",
      detail: input.agents.length
        ? `${formatGovernNumber(input.agents.length)} agents on one page; a run whose agent is outside it keeps the id it carries.`
        : "No agent page was read, so the Agent column shows the id the run carries.",
    },
  ]
}

/**
 * Every open finding the live sources support, ordered by severity then by origin.
 *
 * Rows are only raised from a value the platform wrote: a dependency status, the degraded-mode
 * flag, a queue depth, a null recovery field, or the evidence state of the run rows themselves.
 */
export function buildOverviewAttention(input: {
  health: PublicPlatformHealth | null
  traces: PublicOperatorTraceList | null
  staleness: OverviewStaleness
  healthFailed: boolean
  tracesFailed: boolean
}): OverviewAttentionRow[] {
  const rows: OverviewAttentionRow[] = []
  const health = present(input.health)
  const traces = input.traces

  if (health) {
    const entries = platformDependencyEntries(health)
    for (const [name, status] of entries) {
      const severity = severityForDependency(status)
      if (!severity) continue
      rows.push({
        id: `dependency:${name}`,
        severity,
        title: `${platformDependencyName(name)} reported ${platformDependencyStatusLabel(status).toLowerCase()}`,
        detail: `${status} · read ${reported(health.observed_at)}`,
        origin: "operator.platform.health.v1",
        link: { label: "Open Platform", href: DEPENDENCY_HREF },
      })
    }

    if (health.degraded_mode) {
      rows.push({
        id: "degraded-mode",
        severity: "warning",
        title: "Platform is serving in degraded mode",
        detail: "degraded_mode set in this snapshot",
        origin: "operator.platform.health.v1",
        link: { label: "Open Platform", href: DEPENDENCY_HREF },
      })
    }

    if (health.dlq_depth !== null && health.dlq_depth > 0) {
      rows.push({
        id: "dlq",
        severity: "warning",
        title: `${formatGovernNumber(health.dlq_depth)} item${health.dlq_depth === 1 ? "" : "s"} in the dead-letter queue`,
        detail: "queue depth in this snapshot",
        origin: "operator.platform.health.v1",
        link: { label: "Open ingestion", href: "/platform?tab=pipeline" },
      })
    }

    const unrecorded = [
      health.last_backup_at === null ? "last backup" : null,
      health.last_restore_drill === null ? "restore drill" : null,
      health.deploy_image_digest === null ? "deployed image digest" : null,
      health.outbox_max_aggregate_seq === null ? "outbox watermark" : null,
    ].filter((label): label is string => label !== null)

    if (unrecorded.length) {
      rows.push({
        id: "recovery-unrecorded",
        severity: "info",
        title: `Recovery and chain evidence not recorded: ${unrecorded.join(", ")}`,
        detail: "returned null in this snapshot",
        origin: "operator.platform.health.v1",
        link: { label: "Open recovery", href: "/platform?tab=recovery" },
      })
    }
  }

  if (input.staleness.stale) {
    rows.push({
      id: "stale-snapshot",
      severity: "warning",
      title: `Platform snapshot is ${input.staleness.asSpan}`,
      detail: `older than ${PLATFORM_STALE_AFTER_SECONDS / 60} minutes`,
      origin: "operator.platform.health.v1",
      link: { label: "Re-read", href: DEPENDENCY_HREF },
    })
  }

  if (traces) {
    const attention = exploreAttention(traces.items)
    const scope = `${traces.items.length} run${traces.items.length === 1 ? "" : "s"} on this page`

    if (attention.errors > 0) {
      rows.push({
        id: "runs-failed",
        severity: "warning",
        title: `${attention.errors} of ${scope} reported an error`,
        detail: "proxy status on the rows read",
        origin: OVERVIEW_TRACE_CONTRACT,
        link: { label: "Open Explore", href: `${RUNS_HREF}?status=error` },
      })
    }

    if (attention.brokenPublication > 0) {
      rows.push({
        id: "runs-publication",
        severity: "warning",
        title: `${attention.brokenPublication} of ${scope} have a broken evidence publication`,
        detail: "publication failed, poisoned or unread",
        origin: OVERVIEW_TRACE_CONTRACT,
        link: { label: "Open Explore", href: RUNS_HREF },
      })
    }

    if (attention.incomplete > 0) {
      rows.push({
        id: "runs-incomplete",
        severity: "info",
        title: `${attention.incomplete} of ${scope} recorded an incomplete record`,
        detail: "partial, late, redacted, expired or deleted",
        origin: OVERVIEW_TRACE_CONTRACT,
        link: { label: "Open Explore", href: `${RUNS_HREF}?completeness=partial` },
      })
    }

    if (attention.sampled > 0) {
      rows.push({
        id: "runs-sampled",
        severity: "info",
        title: `${attention.sampled} of ${scope} were sampled captures`,
        detail: "missing spans are expected",
        origin: OVERVIEW_TRACE_CONTRACT,
        link: { label: "Open Explore", href: `${RUNS_HREF}?completeness=sampled` },
      })
    }

    if (traces.truncated && traces.matched_count === null) {
      rows.push({
        id: "runs-scope",
        severity: "info",
        title: "Run totals on this page describe a page, not the organization",
        detail: "truncated, no matched total",
        origin: OVERVIEW_TRACE_CONTRACT,
        link: { label: "Open Explore", href: RUNS_HREF },
      })
    }
  }

  if (input.healthFailed && !health) {
    rows.push({
      id: "health-unread",
      severity: "warning",
      title: "Platform health could not be read",
      detail: "no dependency, queue or recovery claim",
      origin: "operator.platform.health.v1",
      link: { label: "Open Platform", href: DEPENDENCY_HREF },
    })
  }

  if (input.tracesFailed && !traces) {
    rows.push({
      id: "traces-unread",
      severity: "warning",
      title: "Run metadata could not be read",
      detail: "no rows carried over",
      origin: OVERVIEW_TRACE_CONTRACT,
      link: { label: "Open Explore", href: RUNS_HREF },
    })
  }

  return rows.sort(
    (left, right) =>
      GOVERN_SEVERITY_ORDER[left.severity] - GOVERN_SEVERITY_ORDER[right.severity] ||
      left.origin.localeCompare(right.origin) ||
      left.title.localeCompare(right.title),
  )
}

export type OverviewVerdict = {
  tone: "ok" | "warning" | "muted"
  text: string
  caveat: string | null
}

/** One sentence an operator can act on, with the reason it is not stronger than that. */
export function overviewVerdict(input: {
  flags: OverviewFlags
  issues: OverviewAttentionRow[]
  health: PublicPlatformHealth | null
  staleness: OverviewStaleness
}): OverviewVerdict {
  const { flags } = input

  if (flags.authIssue) {
    return {
      tone: "muted",
      text: "Sign in to read this organization.",
      caveat: "Nothing on this page is substituted from preview data.",
    }
  }

  if (flags.loading && !flags.hasOverview) {
    return {
      tone: "muted",
      text: "Reading the organization snapshot.",
      caveat: null,
    }
  }

  if (!flags.hasOverview) {
    return {
      tone: "warning",
      text: "Organization snapshot unavailable.",
      caveat: "No counts are invented for the gap.",
    }
  }

  const critical = input.issues.filter((row) => row.severity === "critical").length
  const warning = input.issues.filter((row) => row.severity === "warning").length

  if (!flags.hasHealth) {
    return {
      tone: "muted",
      text: "Organization counts are read; platform health is not.",
      caveat: "Verdict stays open",
    }
  }

  if (critical > 0) {
    return {
      tone: "warning",
      text: `${critical} critical finding${critical === 1 ? "" : "s"} and ${warning} warning${warning === 1 ? "" : "s"} are open on this snapshot.`,
      caveat: input.staleness.stale ? `Snapshot is ${input.staleness.asSpan}` : null,
    }
  }

  if (warning > 0 || input.issues.length > 0) {
    return {
      tone: warning > 0 ? "warning" : "muted",
      text: `${input.issues.length} reported finding${input.issues.length === 1 ? "" : "s"}; none is critical.`,
      caveat: input.staleness.stale ? `Snapshot is ${input.staleness.asSpan}` : null,
    }
  }

  return {
    tone: "ok",
    text: `No reported issues across ${formatGovernNumber(platformDependencyCounts(platformDependencyEntries(input.health)).total)} dependencies.`,
    caveat: "Observation, not certification",
  }
}

/* --------------------------------------------------------------- panels */

export type OverviewKpiTone = "default" | "warning" | "critical" | "success"

export type OverviewKpi = {
  id: "runs" | "error-rate" | "p95-latency" | "capture" | "ingestion-lag" | "active-users"
  label: string
  value: string
  /** Signed change against an earlier window. `null` when no earlier window was read. */
  delta: string | null
  detail: string
  tone: OverviewKpiTone
  /** The contract behind the value, so a reader can re-check it. */
  source: string
  /**
   * Sparkline values, when a series exists for this figure. Empty when the page
   * read no series for it: a line is not drawn from a single read.
   */
  spark: number[]
}

/**
 * Nearest-rank percentile over the values a read actually returned.
 *
 * Returns `null` for an empty set: a percentile of no rows is not zero, and the
 * caller renders it unreported rather than drawing a zero.
 */
export function percentile(values: number[], rank: number): number | null {
  if (values.length === 0) return null
  const sorted = [...values].sort((left, right) => left - right)
  const position = Math.ceil((rank / 100) * sorted.length) - 1
  return sorted[Math.min(sorted.length - 1, Math.max(0, position))] ?? null
}

/** Durations the list reported; a run with no endpoint carries none and is not counted as 0 ms. */
export function overviewDurations(traces: PublicOperatorTraceList | null): number[] {
  return (traces?.items ?? [])
    .map((trace) => trace.duration_ms)
    .filter((value): value is number => value !== null && Number.isFinite(value))
}

/**
 * A short span for a series window, e.g. `24 h`.
 *
 * The label is a claim, so it is read from the window the response reported
 * rather than hard-coded: a page that asks for a different window must not
 * inherit "24 h" from the default.
 */
export function seriesSpanLabel(series: { from: string; to: string }): string {
  const span = Date.parse(series.to) - Date.parse(series.from)
  if (!Number.isFinite(span) || span <= 0) return "the window"
  if (span % 3_600_000 === 0) return `${span / 3_600_000} h`
  if (span % 60_000 === 0) return `${span / 60_000} m`
  return "the window"
}

/** The bucket width label for the chart data tables, read from the response. */
export function overviewChartBucketLabel(series: { bucket: string }): string {
  return `${series.bucket} buckets`
}

export type OverviewRunChartRow = {
  at: string
  atLabel: string
  runs: number | null
  errors: number | null
  gap: boolean
  status: RunSeriesBucket["status"] | "gap"
}

export type OverviewLatencyChartRow = {
  at: string
  atLabel: string
  p50: number | null
  p95: number | null
  gap: boolean
  status: LatencyPoint["status"] | "gap"
}

/**
 * Rows for the "Chart data" disclosure, built from the series already read.
 *
 * A bucket before retention is a gap, so its values are null rather than zeros;
 * a latency reading the API omitted has no row because the fold never invented
 * one. The timestamp label is the bucket start the response carried.
 */
export function overviewChartRows(series: RunSeries | null | undefined): OverviewRunChartRow[]
export function overviewChartRows(series: LatencySeries | null | undefined): OverviewLatencyChartRow[]
export function overviewChartRows(
  series: RunSeries | LatencySeries | null | undefined,
): OverviewRunChartRow[] | OverviewLatencyChartRow[] {
  if (!series) return []
  if ("buckets" in series) {
    return series.buckets.map((bucket) => ({
      at: bucket.at,
      atLabel: formatGovernStamp(bucket.at),
      runs: bucket.covered ? bucket.total : null,
      errors: bucket.covered ? bucket.error : null,
      gap: !bucket.covered,
      status: bucket.covered ? bucket.status : "gap",
    }))
  }
  return series.points.map((point) => ({
    at: point.at,
    atLabel: formatGovernStamp(point.at),
    p50: point.covered ? point.p50 : null,
    p95: point.covered ? point.p95 : null,
    gap: !point.covered,
    status: point.covered ? point.status : "gap",
  }))
}

/** A positive span as the same short shape, rounding to a minute when it is not round. */
function coveredSpanLabel(span: number): string {
  if (span % 3_600_000 === 0) return `${span / 3_600_000} h`
  if (span % 60_000 === 0) return `${span / 60_000} m`
  return `${Math.max(1, Math.round(span / 60_000))} m`
}

/**
 * The covered part of a read window, when retention cuts its start.
 *
 * The figures are summed over covered buckets only, so a label that says `24 h`
 * over a window retention cut to `6 h` would claim a span that was never read.
 * `null` when nothing was cut, so the caller keeps its plain label.
 */
export function seriesCoverage(series: {
  from: string
  to: string
  coversFrom: string | null
}): { covered: string; window: string } | null {
  if (!series.coversFrom || !startsBeforeRetention(series)) return null
  const start = Date.parse(series.coversFrom)
  const end = Date.parse(series.to)
  const from = Date.parse(series.from)
  if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(from) || end <= start) return null
  return { covered: coveredSpanLabel(end - start), window: coveredSpanLabel(end - from) }
}

/**
 * The latest latency bucket that reported a reading.
 *
 * The API omits a percentile bucket with no observations, so this is the latest
 * bucket that reported — not necessarily the bucket the window closes in. The
 * KPI names that bucket's time unless the point belongs to the current bucket,
 * because labelling a 03:00 reading as "last 1h" would present old data as
 * current.
 *
 * A covered point is one at or after `covers_from`; a point before retention is
 * a gap, not a reading. `null` when the window holds no covered point, so the
 * caller falls back instead of quoting a figure from nothing.
 */
export function latestReportedLatencyPoint(series: LatencySeries | null | undefined): LatencyPoint | null {
  const points = series?.points ?? []
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const point = points[index]
    if (point?.covered) return point
  }
  return null
}

/** Whether a latency point is the bucket the read window closes in. */
export function latencyBucketIsCurrent(
  series: LatencySeries | null | undefined,
  point: LatencyPoint | null,
): boolean {
  if (!series || !point) return false
  const width = bucketWidthMs(series.bucket)
  const current = width === null ? null : closingBucketStart(series.to, width)
  return current !== null && Date.parse(point.at) === current
}

/**
 * A reported bucket's stamp for the KPI label.
 *
 * Clock time is enough inside a day. Across a longer window `00:00 UTC` alone
 * could be any of thirty days, so the date rides with it.
 */
export function latencyBucketStamp(series: LatencySeries, point: LatencyPoint): string {
  const span = Date.parse(series.to) - Date.parse(series.from)
  if (Number.isFinite(span) && span > 24 * 60 * 60 * 1000) {
    return `${formatGovernShortDate(point.at)} ${formatGovernClock(point.at)}`
  }
  return formatGovernClock(point.at)
}

/**
 * The error-rate label: the covered span when retention cut the window, the
 * plain label otherwise, or the page fallback when the series did not resolve.
 */
function errorRateLabel(windowRate: number | null, coverageLabel: string | null, hasRows: boolean): string {
  if (windowRate !== null) return coverageLabel ? `Error rate, ${coverageLabel}` : "Error rate"
  return hasRows ? "Error rate, rows on page" : "Error rate"
}

/**
 * The six figures the page leads with.
 *
 * Three of them are derived from the same live series the charts plot, so the
 * number above a chart cannot disagree with the chart under it:
 *
 * - `Runs` is the sum of the `runs` buckets over the window, but only when at
 *   least one bucket in the window was covered: an all-gap window read nothing,
 *   and a zero there would be a claim the read did not make;
 * - `Error rate` is `sum(errors) / sum(runs)` over the same window, and `0.0%`
 *   when the window holds no run;
 * - `p95 latency` is the p95 of the latest bucket that reported a latency
 *   reading. That is a bucket p95, not a window p95. Its label names that
 *   bucket's clock time, and says `last <bucket>` only when the reading belongs
 *   to the bucket the window closes in: the API omits empty buckets, so a
 *   03:00 reading at noon must not be labelled current.
 *
 * When retention begins after the requested window starts, `Runs` and
 * `Error rate` name the covered span (`6 h of 24 h`) instead of the whole
 * window: the totals were summed over covered buckets only.
 *
 * When a series did not resolve, the figure comes from what this page read and
 * its label says which — `rows on page`, or `matched` when the list reported a
 * matched total — because those readings are not the organization. When there is
 * neither a series nor a row, nothing is claimed.
 *
 * Nothing is projected from an earlier read, and no delta is shown because no
 * earlier window was read.
 */
export function overviewKpis(input: {
  overview: PublicOperatorOverview | null
  health: PublicPlatformHealth | null
  traces: PublicOperatorTraceList | null
  /** The live runs/errors series, when the caller resolved one. */
  series?: RunSeries | null
  /** The live latency series, when the caller resolved one. */
  latencySeries?: LatencySeries | null
}): OverviewKpi[] {
  const counts = input.overview?.counts ?? null
  const items = input.traces?.items ?? []
  const returned = input.traces?.returned_count ?? items.length
  const matched = input.traces?.matched_count ?? null
  const durations = overviewDurations(input.traces)
  const rowErrors = items.filter((trace) => trace.status === "error").length
  const complete = items.filter((trace) => trace.evidence.completeness === "complete").length
  const rowP95 = percentile(durations, 95)
  const lag = input.health?.ingestion_lag_seconds ?? null

  const series = input.series ?? null
  const buckets = series?.buckets.filter((bucket) => bucket.covered) ?? []
  /*
   * A total is a window total only when the window held a covered bucket. An
   * all-gap series (a window entirely before retention) folds to zeroes, and
   * printing those would claim `Runs, 24 h 0` for a window where nothing at all
   * was read. With no covered bucket the figure falls back to the rows read.
   */
  const windowCovered = buckets.length > 0
  const windowRuns = series && windowCovered ? series.totals.total : null
  const windowErrors = series && windowCovered ? series.totals.error : null
  const windowSpan = series ? seriesSpanLabel(series) : null
  /*
   * A label that says `24 h` over a window retention cut to `6 h` claims a span
   * that was never read. The covered span is named instead, and only the long
   * explanation in the About disclosure says why the span is short.
   */
  const coverage = series && windowCovered ? seriesCoverage(series) : null
  const coverageLabel = coverage ? `${coverage.covered} of ${coverage.window}` : null
  const windowRate =
    windowRuns === null || windowErrors === null ? null : windowRuns === 0 ? 0 : (windowErrors / windowRuns) * 100

  const latencyPoint = latestReportedLatencyPoint(input.latencySeries)
  const latencyBucket = input.latencySeries?.bucket ?? null
  const latencyIsCurrent = latencyBucketIsCurrent(input.latencySeries, latencyPoint)
  const latencyStamp =
    input.latencySeries && latencyPoint ? latencyBucketStamp(input.latencySeries, latencyPoint) : null

  const runsSpark = buckets.map((bucket) => bucket.total)
  /* A per-bucket share, so the sparkline's label ("error rate per bucket") is true. */
  const errorSpark = buckets.map((bucket) => (bucket.total === 0 ? 0 : (bucket.error / bucket.total) * 100))

  return [
    {
      id: "runs",
      label:
        windowRuns !== null && windowSpan !== null
          ? `Runs, ${coverageLabel ?? windowSpan}`
          : input.traces
            ? matched === null
              ? "Runs, rows on page"
              : "Runs, matched"
            : "Runs",
      value:
        windowRuns !== null
          ? formatGovernNumber(windowRuns)
          : input.traces
            ? formatGovernNumber(matched ?? returned)
            : "Not reported",
      delta: null,
      detail:
        windowRuns !== null
          ? `${formatGovernNumber(windowRuns)} run${windowRuns === 1 ? "" : "s"} summed across ${formatGovernNumber(
              buckets.length,
            )} ${series?.bucket ?? ""} buckets`
          : input.traces
            ? matched === null
              ? `${rowCount(returned)} read · no matched total reported`
              : `${rowCount(returned)} read · ${formatGovernNumber(matched)} matched`
            : "operator.trace-list.v1 did not resolve.",
      tone: "default",
      source: windowRuns !== null ? OVERVIEW_SERIES_CONTRACT : OVERVIEW_TRACE_CONTRACT,
      spark: runsSpark,
    },
    {
      id: "error-rate",
      label: errorRateLabel(windowRate, coverageLabel, items.length > 0),
      value:
        windowRate !== null
          ? formatGovernPercent(windowRate)
          : items.length
            ? formatGovernPercent((rowErrors / items.length) * 100)
            : "Not reported",
      delta: null,
      detail:
        windowRate !== null
          ? `${formatGovernNumber(windowErrors ?? 0)} errors across ${formatGovernNumber(windowRuns ?? 0)} runs in ${
              coverage ? `the covered ${coverage.covered}` : "the window"
            }`
          : items.length
            ? `${formatGovernNumber(rowErrors)} of ${rowCount(items.length)} read reported an error`
            : "No run rows were read, so no rate is computed.",
      tone: (windowRate !== null ? (windowErrors ?? 0) : rowErrors) > 0 ? "warning" : "default",
      source: windowRate !== null ? OVERVIEW_SERIES_CONTRACT : OVERVIEW_TRACE_CONTRACT,
      spark: errorSpark,
    },
    {
      id: "p95-latency",
      label:
        latencyPoint && latencyBucket
          ? latencyIsCurrent
            ? `p95 latency, last ${latencyBucket}`
            : `p95 latency, ${latencyStamp ?? latencyBucket}`
          : durations.length
            ? "p95 latency, rows on page"
            : "p95 latency",
      value: latencyPoint ? formatDuration(latencyPoint.p95) : rowP95 === null ? "Not reported" : formatDuration(rowP95),
      delta: null,
      detail: latencyPoint
        ? `p95 of the ${latencyBucket} bucket starting ${latencyPoint.at}; the latest bucket that reported, and a bucket p95, not a window p95`
        : durations.length > 0
          ? `p95 of ${formatGovernNumber(durations.length)} durations read`
          : "No run read a duration, so no percentile is computed.",
      tone: "default",
      source: latencyPoint ? OVERVIEW_SERIES_CONTRACT : OVERVIEW_TRACE_CONTRACT,
      spark: [],
    },
    {
      id: "capture",
      label: "Complete capture",
      value: items.length ? formatGovernPercent((complete / items.length) * 100) : "Not reported",
      delta: null,
      detail: items.length
        ? `${formatGovernNumber(complete)} of ${rowCount(items.length)} read are complete`
        : "No run rows were read, so no share is computed.",
      tone: items.length > 0 && complete < items.length ? "warning" : "default",
      source: OVERVIEW_TRACE_CONTRACT,
      spark: [],
    },
    {
      id: "ingestion-lag",
      label: "Ingestion lag",
      value: lag === null ? "Not recorded" : `${formatGovernNumber(Math.round(lag))} s`,
      delta: null,
      detail:
        input.health === null
          ? "operator.platform.health.v1 did not resolve."
          : lag === null
            ? "The snapshot returned null for ingestion_lag_seconds."
            : "As reported by this snapshot; no bound is asserted.",
      tone: "default",
      source: "operator.platform.health.v1",
      spark: [],
    },
    {
      id: "active-users",
      label: "Active users",
      value: counts ? formatGovernNumber(counts.active_users) : "Not reported",
      delta: null,
      detail: counts
        ? `${formatGovernNumber(counts.active_agents)} of ${formatGovernNumber(counts.agents)} agents active`
        : "The organization snapshot did not resolve.",
      tone: "default",
      source: "operator.overview.v1",
      spark: [],
    },
  ]
}

export type OverviewEvidenceTone = "ok" | "warn" | "info" | "memory" | "crit" | "neutral"

/** Completeness, as a badge tone. Colour is never the only signal: the label rides with it. */
export function rowCount(value: number): string {
  return `${formatGovernNumber(value)} ${value === 1 ? "row" : "rows"}`
}

function evidenceTone(completeness: PublicOperatorTrace["evidence"]["completeness"]): OverviewEvidenceTone {
  if (completeness === "complete") return "ok"
  if (completeness === "sampled") return "info"
  if (completeness === "redacted") return "memory"
  if (completeness === "expired" || completeness === "deleted") return "crit"
  if (completeness === "simulated") return "neutral"
  return "warn"
}

export type OverviewCaptureBand = {
  id: "complete" | "partial" | "sampled" | "late" | "redacted" | "other"
  label: string
  count: number
  /** Share of the rows on the page, 0–100. */
  share: number
  /** Token for the dot and the segment, so the bar and the legend cannot disagree. */
  colour: string
  /** The contract codes folded into this band. */
  codes: string[]
}

/**
 * Capture completeness across the rows this page read.
 *
 * The six bands are the design's; the contract's eight codes fold into them, and
 * the folded codes are named on the band so nothing is quietly dropped. Shares
 * are of the rows read, not of the organization: the list reports no window
 * total.
 */
export function overviewCaptureBands(traces: PublicOperatorTraceList | null): OverviewCaptureBand[] {
  const items = traces?.items ?? []
  const groups: Array<Omit<OverviewCaptureBand, "count" | "share">> = [
    { id: "complete", label: "complete", colour: "var(--ix-ok)", codes: ["complete"] },
    { id: "partial", label: "partial", colour: "var(--ix-warn)", codes: ["partial"] },
    { id: "sampled", label: "sampled", colour: "var(--ix-info)", codes: ["sampled"] },
    { id: "late", label: "late", colour: "var(--ix-gold)", codes: ["late"] },
    { id: "redacted", label: "redacted", colour: "var(--ix-memory)", codes: ["redacted"] },
    { id: "other", label: "other", colour: "var(--ix-fg-off)", codes: ["expired", "deleted", "simulated"] },
  ]
  return groups.map((group) => {
    const count = items.filter((trace) => group.codes.includes(trace.evidence.completeness)).length
    return { ...group, count, share: items.length === 0 ? 0 : (count / items.length) * 100 }
  })
}

export type OverviewRunRow = {
  id: string
  shortId: string
  traceId: string
  agentId: string | null
  agentName: string | null
  status: PublicOperatorTrace["status"]
  statusLabel: string
  durationMs: number | null
  durationLabel: string
  completeness: PublicOperatorTrace["evidence"]["completeness"]
  completenessLabel: string
  evidenceTone: OverviewEvidenceTone
  startedAt: string
  atLabel: string
}

/**
 * The Recent runs table: one row per run the list returned, newest first.
 *
 * The agent name is joined from the agents page because the trace row carries an
 * id only. A run whose agent is outside that page keeps the id it has; a name is
 * never guessed from a prefix.
 */
export function overviewRunRows(
  traces: PublicOperatorTraceList | null,
  agents: Array<{ id: string; name: string }>,
): OverviewRunRow[] {
  const names = new Map(agents.map((agent) => [agent.id, agent.name]))
  return (traces?.items ?? []).map((trace) => ({
    id: trace.run_id,
    shortId: trace.run_id.slice(0, 8),
    traceId: trace.trace_id,
    agentId: trace.agent_id,
    agentName: trace.agent_id ? (names.get(trace.agent_id) ?? null) : null,
    status: trace.status,
    statusLabel: trace.status === "error" ? "error" : "ok",
    durationMs: trace.duration_ms,
    durationLabel: trace.duration_ms === null ? "Not recorded" : formatDuration(trace.duration_ms),
    completeness: trace.evidence.completeness,
    completenessLabel: trace.evidence.completeness,
    evidenceTone: evidenceTone(trace.evidence.completeness),
    startedAt: trace.started_at,
    atLabel: formatGovernClock(trace.started_at),
  }))
}

export type OverviewLatency = {
  p50: number | null
  p95: number | null
  count: number
  /** Unique histogram upper bounds, in ms, and how many runs fell in each bin. */
  bins: number[]
  counts: number[]
  maximum: number | null
}/**
 * Latency of the rows this page read.
 *
 * The histogram is of reported durations only: a run whose `duration_ms` is null
 * carried no endpoint, so it is not a zero-length run and is not binned as one.
 * The bin edges are printed by the caller, so a reader can check the shape
 * against the numbers.
 */
export function overviewLatency(traces: PublicOperatorTraceList | null, binCount = 10): OverviewLatency {
  const values = overviewDurations(traces)
  if (values.length === 0) {
    return { p50: null, p95: null, count: 0, bins: [], counts: [], maximum: null }
  }
  const maximum = Math.max(...values)
  const span = maximum > 0 ? maximum : 1
  const step = span / binCount
  const counts = Array.from({ length: binCount }, () => 0)
  for (const value of values) {
    const index = Math.min(binCount - 1, Math.floor(value / step))
    counts[index] = (counts[index] ?? 0) + 1
  }
  return {
    p50: percentile(values, 50),
    p95: percentile(values, 95),
    count: values.length,
    bins: Array.from({ length: binCount }, (_, index) => Math.round(step * (index + 1))),
    counts,
    maximum,
  }
}

/** Absolute stamps for the footer of the runs panel: relative in cells, absolute on hover. */
export function overviewRunsWindow(traces: PublicOperatorTraceList | null): string {
  if (!traces) return "No window observed."
  return `Query window ${formatGovernStampSeconds(traces.query_start)} → ${formatGovernStampSeconds(traces.query_end)}`
}

export const OVERVIEW_NOTES: { lead: string; body: string }[] = [
  {
    lead: "This page is a summary of seven reads, not a fourth data source.",
    body: "Every figure is a field one of them returned or a statistic of the values it returned: operator.context.v1, operator.overview.v1, operator.platform.health.v1, operator.trace-list.v1, operator.agents.v1, and the two operator.timeseries.read.v1 reads behind the charts. The finding list only restates what those reads already reported.",
  },
  {
    lead: "The run tile and the charts read the same window.",
    body: "Runs, error rate and p95 latency are derived from operator.timeseries.read.v1, so they describe the window the charts plot rather than the handful of rows below them. Runs is the sum of that window's run buckets and error rate is its errors over its runs. p95 latency is the p95 of the last bucket, not a percentile of the whole window, and its label names that bucket. When retention begins after the window starts, Runs and error rate cover only the covered span, and their labels name it.",
  },
  {
    lead: "Counts describe what was returned, not what exists.",
    body: "When the timeseries read is refused, Runs, error rate and p95 latency fall back to the run rows this page read — the matched total when the list reports one — and their labels say which. A matched total is shown only when the list contract reports one; a truncated page without a matched total is labelled as such.",
  },
  {
    lead: "Health is an observation, and it goes stale.",
    body: `A snapshot older than ${PLATFORM_STALE_AFTER_SECONDS / 60} minutes is marked stale and its findings stay on the list with that caveat. The page never blends an old snapshot into a new one.`,
  },
  {
    lead: "Certification is a separate claim.",
    body: "Evidence coverage is not connected to this surface, so it is shown as pending with the contract it needs rather than inferred from a healthy dependency list.",
  },
]
