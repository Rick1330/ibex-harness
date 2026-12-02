import type { OperatorTimeseries, OperatorTimeseriesPoint } from "~~/shared/operator/contracts"
import type { SurfaceKey } from "~~/shared/operator/surfaces"
import type { SurfaceDataStatus, SurfaceSource } from "@/lib/surface-data"
import { useLiveTimeseries, type TimeseriesWindow } from "@/lib/timeseries-read"

/**
 * The live latency window (`operator.timeseries.read.v1`, `metric=latency`).
 *
 * The route returns `latency_p50` and `latency_p95` per bucket. The fold keeps
 * them as two lines on one time axis and drops a bucket that is missing either
 * percentile, because a line drawn through an absent reading would be an
 * interpolation the API never served.
 *
 * Percentiles are of the whole window, not of the five rows a page happened to
 * load. That distinction is the reason this panel reads the route instead of
 * computing a running percentile over `operator.trace-list.v1`.
 */

export type LatencyPoint = {
  at: string
  p50: number
  p95: number
  complete: boolean
  /** False when the bucket predates `covers_from`; it is a gap, not a zero. */
  covered: boolean
}

export type LatencySeries = {
  points: LatencyPoint[]
  from: string
  to: string
  maximum: number
  bucket: string
  sampled: boolean
  sampleReason: string | null
  coversFrom: string | null
  endsAt: string | null
}

function pointsByAt(series: OperatorTimeseries, key: string): Map<string, OperatorTimeseriesPoint> {
  const found = series.series.find((entry) => entry.key === key)
  return new Map((found?.points ?? []).map((point) => [point.at, point]))
}

function coversFromOf(series: OperatorTimeseries): string | null {
  const p50 = series.series.find((entry) => entry.key === "latency_p50")
  return p50?.covers_from ?? null
}

export function foldLatencySeries(timeseries: OperatorTimeseries): LatencySeries {
  const p50 = pointsByAt(timeseries, "latency_p50")
  const p95 = pointsByAt(timeseries, "latency_p95")
  const coversFrom = coversFromOf(timeseries)
  const coversFromMs = coversFrom ? Date.parse(coversFrom) : Number.NEGATIVE_INFINITY
  const at = [...p50.keys()].sort((left, right) => Date.parse(left) - Date.parse(right))
  const points: LatencyPoint[] = []
  for (const stamp of at) {
    const median = p50.get(stamp)
    const tail = p95.get(stamp)
    if (!median || !tail) continue
    points.push({
      at: stamp,
      p50: median.value,
      p95: tail.value,
      complete: median.complete,
      covered: Date.parse(stamp) >= coversFromMs,
    })
  }
  const last = points[points.length - 1]
  return {
    points,
    from: timeseries.from,
    to: timeseries.to,
    maximum: points.reduce((peak, point) => (point.covered ? Math.max(peak, point.p95) : peak), 0),
    bucket: timeseries.bucket,
    sampled: timeseries.sampled,
    sampleReason: timeseries.sample_reason,
    coversFrom,
    endsAt: last && !last.complete ? last.at : null,
  }
}

export type LiveLatencySeries = {
  series: LatencySeries | null
  status: SurfaceDataStatus
  pending: boolean
  reason: string | null
  source: SurfaceSource
  refresh: () => Promise<void>
}

export function useLiveLatencySeries(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  window?: () => TimeseriesWindow | null
}): LiveLatencySeries {
  const read = useLiveTimeseries({
    cacheKey: options.cacheKey,
    surfaceKey: options.surfaceKey,
    metric: "latency",
    window: options.window,
  })

  return {
    get series(): LatencySeries | null {
      return read.data ? foldLatencySeries(read.data) : null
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
