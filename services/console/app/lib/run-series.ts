import type { OperatorTimeseries, OperatorTimeseriesPoint } from "~~/shared/operator/contracts"
import type { SurfaceKey } from "~~/shared/operator/surfaces"
import type { SurfaceDataStatus, SurfaceSource } from "@/lib/surface-data"
import { useLiveTimeseries, type TimeseriesWindow } from "@/lib/timeseries-read"

/**
 * The live runs/errors series (`operator.timeseries.read.v1`), shared by
 * Overview ("Runs and errors") and Explore ("Runs over time").
 *
 * The route returns the `runs` and `errors` series as two arrays keyed by
 * bucket start. The fold joins them into one bar per bucket, clamps an
 * impossible error count rather than drawing a negative ok segment, and marks
 * buckets before `covers_from` as a retention gap so the chart cannot paint
 * them as zero runs.
 *
 * The fold is pure so both pages and the unit tests share one bucketing rule.
 */

export const RUN_SERIES_CONTRACT = "operator.timeseries.read.v1"

export type RunSeriesBucket = {
  at: string
  ok: number
  error: number
  total: number
  /** False for the still-open bucket at the end of the window. */
  complete: boolean
  /** False when the bucket predates `covers_from`; it is a gap, not a zero. */
  covered: boolean
}

export type RunSeries = {
  buckets: RunSeriesBucket[]
  from: string
  to: string
  /** The tallest covered bucket, so a caller can scale a bar without recomputing. */
  maximum: number
  /** Bucket width as the contract states it, e.g. `1h`. */
  bucket: string
  sampled: boolean
  /** Why the API downsampled, when it says so. */
  sampleReason: string | null
  /** Where retention begins; buckets before it are gaps. */
  coversFrom: string | null
  /** The open bucket, when the contract says the last one is still filling. */
  endsAt: string | null
  totals: { ok: number; error: number; total: number }
}

function pointsByAt(series: OperatorTimeseries, key: string): Map<string, OperatorTimeseriesPoint> {
  const found = series.series.find((entry) => entry.key === key)
  return new Map((found?.points ?? []).map((point) => [point.at, point]))
}

function coversFromOf(series: OperatorTimeseries): string | null {
  const runs = series.series.find((entry) => entry.key === "runs")
  return runs?.covers_from ?? null
}

/**
 * Fold the live series into one bar per bucket: runs (ok) plus errored.
 *
 * The bar height is the total and the cap is the error share, exactly as the
 * board draws it. An error count larger than the run count is impossible in the
 * data model; the fold clamps rather than drawing a negative ok segment.
 */
export function foldRunSeries(timeseries: OperatorTimeseries): RunSeries {
  const runs = pointsByAt(timeseries, "runs")
  const errors = pointsByAt(timeseries, "errors")
  const coversFrom = coversFromOf(timeseries)
  const coversFromMs = coversFrom ? Date.parse(coversFrom) : Number.NEGATIVE_INFINITY
  const at = [...runs.keys()].sort((left, right) => Date.parse(left) - Date.parse(right))
  const buckets = at.map((stamp) => {
    const covered = Date.parse(stamp) >= coversFromMs
    const total = covered ? (runs.get(stamp)?.value ?? 0) : 0
    const error = covered ? Math.min(errors.get(stamp)?.value ?? 0, total) : 0
    return {
      at: stamp,
      total,
      error,
      ok: Math.max(0, total - error),
      complete: runs.get(stamp)?.complete ?? true,
      covered,
    }
  })
  const last = buckets[buckets.length - 1]
  return {
    buckets,
    from: timeseries.from,
    to: timeseries.to,
    maximum: buckets.reduce((peak, bucket) => Math.max(peak, bucket.total), 0),
    bucket: timeseries.bucket,
    sampled: timeseries.sampled,
    sampleReason: timeseries.sample_reason,
    coversFrom,
    endsAt: last && !last.complete ? last.at : null,
    totals: buckets.reduce(
      (totals, bucket) => ({
        ok: totals.ok + bucket.ok,
        error: totals.error + bucket.error,
        total: totals.total + bucket.total,
      }),
      { ok: 0, error: 0, total: 0 },
    ),
  }
}

/** Whether any covered bucket falls inside the window a reader selected. */
export function seriesOverlapsWindow(series: RunSeries, from: string | null, to: string | null): boolean {
  const start = from ? Date.parse(from) : Number.NEGATIVE_INFINITY
  const end = to ? Date.parse(to) : Number.POSITIVE_INFINITY
  return series.buckets.some((bucket) => {
    if (!bucket.covered) return false
    const at = Date.parse(bucket.at)
    return Number.isFinite(at) && at >= start && at < end
  })
}

export type LiveRunSeries = {
  series: RunSeries | null
  status: SurfaceDataStatus
  pending: boolean
  reason: string | null
  source: SurfaceSource
  refresh: () => Promise<void>
}

/** One live runs read, resolved through the seam; null data is a refusal, not a fixture. */
export function useLiveRunSeries(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  window?: () => TimeseriesWindow | null
}): LiveRunSeries {
  const read = useLiveTimeseries({
    cacheKey: options.cacheKey,
    surfaceKey: options.surfaceKey,
    metric: "runs",
    window: options.window,
  })

  return {
    get series(): RunSeries | null {
      return read.data ? foldRunSeries(read.data) : null
    },
    get status(): SurfaceDataStatus {
      return read.status
    },
    get pending(): boolean {
      return read.pending
    },
    get reason(): string | null {
      return read.reason
    },
    get source(): SurfaceSource {
      return read.source
    },
    refresh: read.refresh,
  }
}
