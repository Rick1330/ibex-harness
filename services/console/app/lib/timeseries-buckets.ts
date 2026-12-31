import { formatGovernClock, formatGovernStamp } from "@/lib/govern-format"

/**
 * The bucket widths `operator.timeseries.read.v1` serves, in milliseconds.
 *
 * The folds and the latency geometry all step a bucket by one of these widths.
 * Keeping the table in one place means the `complete` decision and a line break
 * are measured against the same width.
 */

/** The bucket widths the timeseries contract serves, in milliseconds. */
export const BUCKET_WIDTH_MS: Readonly<Record<string, number>> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "6h": 6 * 60 * 60_000,
  "1d": 24 * 60 * 60_000,
}

/** `null` when the contract reports a bucket the console does not know how to step. */
export function bucketWidthMs(bucket: string): number | null {
  return BUCKET_WIDTH_MS[bucket] ?? null
}

/**
 * The time range a bucket covers, for the chart inspection readouts.
 *
 * The start always carries its UTC date, and an end in a later UTC day (a
 * midnight crossing, including every daily bucket) carries its date too, so
 * consecutive daily buckets never render the same `00:00–00:00` label.
 * A bucket the contract names but this console cannot step falls back to the
 * bucket's start instant rather than inventing an end.
 */
export function bucketRangeLabel(at: string, bucket: string): string {
  const start = Date.parse(at)
  if (!Number.isFinite(start)) return "Unknown bucket"
  const width = bucketWidthMs(bucket)
  if (width === null) return `${formatGovernStamp(at)} bucket`
  const end = new Date(start + width).toISOString()
  const startStamp = formatGovernStamp(new Date(start).toISOString())
  if (new Date(start).toISOString().slice(0, 10) !== end.slice(0, 10)) {
    return `${startStamp}–${formatGovernStamp(end)}`
  }
  const endClock = formatGovernClock(end).replace(/ UTC$/, "")
  return `${startStamp}–${endClock} UTC`
}
