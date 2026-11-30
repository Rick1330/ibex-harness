import { resolveSurfaceResult, type SurfaceDataStatus, type SurfaceResolution, type SurfaceSource } from "@/lib/surface-data"
import type { ProposedSeriesPoint, ProposedTimeseries } from "@/lib/v2-contracts"
import { fixtures } from "@/lib/v2-fixtures"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed runs/errors series, shared by Overview ("Runs and errors") and
 * Explore ("Runs over time").
 *
 * No route serves bucketed run counts: `operator.trace-list.v1` answers one page
 * of runs and reports no window aggregate, so a chart of runs per bucket has no
 * served source. It is modelled by `v2-contracts/timeseries` and handed to the
 * page through the seam's pure resolver with `availability: "preview"`, which is
 * what makes it resolve as a labelled fixture instead of a live read. Every
 * consumer must render it as `fixture` — never as `Live` — and name
 * `operator.timeseries.read` wherever the window aggregate itself is claimed.
 *
 * The fold is pure so both pages and the unit tests share one bucketing rule.
 */

export const RUN_SERIES_CONTRACT = "operator.timeseries.read"

export type RunSeriesBucket = {
  at: string
  ok: number
  error: number
  total: number
  /** False for the still-open bucket at the end of the window. */
  complete: boolean
}

export type RunSeries = {
  buckets: RunSeriesBucket[]
  from: string
  to: string
  /** The tallest bucket, so a caller can scale a bar without recomputing. */
  maximum: number
  /** Bucket width as the contract states it, e.g. `1h`. */
  bucket: string
  sampled: boolean
  /** The open bucket, when the contract says the last one is still filling. */
  endsAt: string | null
  totals: { ok: number; error: number; total: number }
}

function pointsByAt(series: ProposedTimeseries, key: string): Map<string, ProposedSeriesPoint> {
  const found = series.series.find((entry) => entry.key === key)
  return new Map((found?.points ?? []).map((point) => [point.at, point]))
}

/**
 * Fold the proposed series into one bar per bucket: runs (ok) plus errored.
 *
 * The bar height is the total and the cap is the error share, exactly as the
 * board draws it. An error count larger than the run count is impossible in the
 * data model; the fold clamps rather than drawing a negative ok segment.
 */
export function foldRunSeries(timeseries: ProposedTimeseries): RunSeries {
  const runs = pointsByAt(timeseries, "runs")
  const errors = pointsByAt(timeseries, "errors")
  const at = [...runs.keys()].sort((left, right) => Date.parse(left) - Date.parse(right))
  const buckets = at.map((stamp) => {
    const total = runs.get(stamp)?.value ?? 0
    const error = Math.min(errors.get(stamp)?.value ?? 0, total)
    return {
      at: stamp,
      total,
      error,
      ok: Math.max(0, total - error),
      complete: runs.get(stamp)?.complete ?? true,
    }
  })
  const last = buckets[buckets.length - 1]
  return {
    buckets,
    from: timeseries.from,
    to: timeseries.to,
    maximum: buckets.reduce((peak, bucket) => Math.max(peak, bucket.total), 0),
    bucket: timeseries.series.find((entry) => entry.key === "runs")?.bucket ?? "1h",
    sampled: timeseries.sampled,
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

/** Whether any bucket falls inside the window a reader selected. */
export function seriesOverlapsWindow(series: RunSeries, from: string | null, to: string | null): boolean {
  const start = from ? Date.parse(from) : Number.NEGATIVE_INFINITY
  const end = to ? Date.parse(to) : Number.POSITIVE_INFINITY
  return series.buckets.some((bucket) => {
    const at = Date.parse(bucket.at)
    return Number.isFinite(at) && at >= start && at < end
  })
}

export type ProposedRunSeries = {
  data: RunSeries
  status: SurfaceDataStatus
  source: SurfaceSource
}

/**
 * Resolve the proposed series once per page.
 *
 * `useAsyncData` needs one value per key and the resolver is synchronous for a
 * preview availability, so this is a hydration-stable resolve, not a fetch. A
 * live surface can never receive this data through the live path: the seam is
 * asked for `availability: "preview"` explicitly, and the answer is always
 * reported as `fixture`.
 */
export function useProposedRunSeries(options: { cacheKey: string; surfaceKey: SurfaceKey }): ProposedRunSeries {
  const resolved = useAsyncData<SurfaceResolution<ProposedTimeseries>>(
    `proposed-contract:${options.cacheKey}`,
    () =>
      resolveSurfaceResult<ProposedTimeseries>({
        surfaceKey: options.surfaceKey,
        availability: "preview",
        readLive: async () => {
          throw new Error("The runs timeseries is not part of a served contract yet.")
        },
        fixture: fixtures.sessionsTimeseries,
      }),
    { immediate: true, server: true, watch: [] },
  )

  const resolution: SurfaceResolution<ProposedTimeseries> = resolved.data.value ?? {
    status: "fixture",
    data: fixtures.sessionsTimeseries,
    source: { kind: "fixture", surfaceKey: options.surfaceKey, label: "Preview · fixtures" },
    error: null,
  }

  return {
    data: foldRunSeries(resolution.data ?? fixtures.sessionsTimeseries),
    status: resolution.status,
    source: resolution.source,
  }
}
