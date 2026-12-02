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
