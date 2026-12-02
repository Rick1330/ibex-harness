import { bucketWidthMs } from "@/lib/timeseries-buckets"

/**
 * Why a timeseries point is not final, as far as a reader can see.
 *
 * `operator.timeseries.read.v1` sets `complete: false` for two different
 * reasons and the response does not say which: the bucket was clipped by the
 * window or the retention edge, or it has not elapsed yet and is still filling.
 * The console has `at`, `bucket` and `observed_at`, which is enough to tell them
 * apart. A finished window read hours later is therefore `partial`, never
 * `still-open`.
 */

export type PointStatus = "complete" | "still-open" | "partial"

export type PointStatusContext = {
  /** Bucket width as the contract states it, e.g. `1h`. */
  bucket: string
  /** When the API observed the series, or null when the read did not carry it. */
  observedAt: string | null | undefined
  /** Where retention begins, when the series reports a floor. */
  coversFrom?: string | null
}

export type StatusPoint = {
  at: string
  complete: boolean
}

/**
 * `still-open` while `at + bucket` is after `observed_at`; otherwise `partial`
 * when the API marked the point incomplete or it starts before `covers_from`,
 * and `complete` when every row it spans was counted.
 *
 * A missing or malformed `observed_at` cannot prove a bucket is still filling,
 * so the API's flag is the only signal there: it is reported as `partial`, never
 * as `still-open`.
 */
export function pointStatus(point: StatusPoint, context: PointStatusContext): PointStatus {
  const width = bucketWidthMs(context.bucket)
  const at = Date.parse(point.at)
  const observed = context.observedAt ? Date.parse(context.observedAt) : Number.NaN
  if (width !== null && Number.isFinite(at) && Number.isFinite(observed) && at + width > observed) {
    return "still-open"
  }
  const coversFrom = context.coversFrom ? Date.parse(context.coversFrom) : Number.NaN
  if (!point.complete) return "partial"
  if (Number.isFinite(at) && Number.isFinite(coversFrom) && at < coversFrom) return "partial"
  return "complete"
}
