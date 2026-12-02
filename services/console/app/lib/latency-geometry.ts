import type { LatencyPoint, LatencySeries } from "@/lib/latency-series"

/**
 * Geometry for the Latency chart, kept out of the component so it can be tested.
 *
 * `operator.timeseries.read.v1` omits a percentile bucket that had no
 * observations. Spacing the surviving readings by array index would draw 12:00,
 * 12:15 and 18:00 equally far apart and join them with one continuous line, so
 * an idle afternoon would read as steady latency. Every position here is the
 * reading's elapsed time within the requested `from`/`to`, and a run of readings
 * ends wherever a bucket did not report: the line breaks instead of crossing the
 * gap.
 */

/** The bucket widths the timeseries contract serves, in milliseconds. */
export const BUCKET_WIDTH_MS: Readonly<Record<string, number>> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "6h": 6 * 60 * 60_000,
  "1d": 24 * 60 * 60_000,
}

/** `null` when the contract reports a bucket the chart does not know how to step. */
export function bucketWidthMs(bucket: string): number | null {
  return BUCKET_WIDTH_MS[bucket] ?? null
}

export type LatencyAxisAnchor = "start" | "middle" | "end"

export type LatencyAxisPoint = {
  at: string
  /** Position within the requested window: 0 at `from`, 1 at `to`. */
  fraction: number
  p50: number
  p95: number
}

export type LatencyAxisTick = {
  at: string
  fraction: number
  anchor: LatencyAxisAnchor
}

export type LatencyGeometry = {
  points: LatencyAxisPoint[]
  /** Contiguous runs: a new run starts where the next bucket did not report. */
  runs: LatencyAxisPoint[][]
  ticks: LatencyAxisTick[]
}

/** Five labels across a window that reports more than one bucket. */
const TICK_FRACTIONS = [0, 0.25, 0.5, 0.75, 1] as const

function clamp(value: number): number {
  return Math.min(1, Math.max(0, value))
}

/** Where an instant sits within `from`/`to`, clamped to the window. */
export function timeFraction(at: string, from: string, to: string): number | null {
  const start = Date.parse(from)
  const end = Date.parse(to)
  const time = Date.parse(at)
  if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(time)) return null
  const span = end - start
  if (span <= 0) return 0.5
  return clamp((time - start) / span)
}

/**
 * The start of the bucket the read window closes in.
 *
 * `to` is exclusive, so the closing bucket is the one containing the instant
 * just before it: a 12:00–15:00 window with 1h buckets closes in the 14:00
 * bucket, and a window ending at 15:12 closes in the 15:00 one.
 */
export function closingBucketStart(to: string, widthMs: number): number | null {
  const end = Date.parse(to)
  if (!Number.isFinite(end) || !(widthMs > 0)) return null
  return Math.floor((end - 1) / widthMs) * widthMs
}

function geometryPoints(series: LatencySeries): LatencyAxisPoint[] {
  return series.points
    .filter((point: LatencyPoint) => point.covered)
    .map((point) => ({
      at: point.at,
      fraction: timeFraction(point.at, series.from, series.to) ?? 0,
      p50: point.p50,
      p95: point.p95,
    }))
}

function runsOf(points: LatencyAxisPoint[], widthMs: number | null): LatencyAxisPoint[][] {
  const runs: LatencyAxisPoint[][] = []
  let run: LatencyAxisPoint[] = []
  let previous: number | null = null
  for (const point of points) {
    const at = Date.parse(point.at)
    if (previous !== null && widthMs !== null && at - previous > widthMs) {
      runs.push(run)
      run = []
    }
    run.push(point)
    previous = at
  }
  if (run.length > 0) runs.push(run)
  return runs
}

function ticksOf(points: LatencyAxisPoint[], from: string, to: string): LatencyAxisTick[] {
  // A chart with a single reading labels that reading at the position it is
  // drawn: one label at the left edge with a start anchor would sit away from
  // its own marker.
  if (points.length === 1) {
    const only = points[0]!
    return [{ at: only.at, fraction: only.fraction, anchor: "middle" }]
  }
  const start = Date.parse(from)
  const end = Date.parse(to)
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
    return [{ at: from, fraction: 0, anchor: "middle" }]
  }
  return TICK_FRACTIONS.map((fraction, index) => ({
    at: new Date(start + fraction * (end - start)).toISOString(),
    fraction,
    anchor: index === 0 ? "start" : index === TICK_FRACTIONS.length - 1 ? "end" : "middle",
  }))
}

export function latencyGeometry(series: LatencySeries): LatencyGeometry {
  const points = geometryPoints(series)
  return {
    points,
    runs: runsOf(points, bucketWidthMs(series.bucket)),
    ticks: ticksOf(points, series.from, series.to),
  }
}
