/**
 * Retention coverage of a requested window.
 *
 * `operator.timeseries.read.v1` omits a bucket that had no observations, so a
 * window that begins before retention can come back with no leading bucket at
 * all: nothing in the returned points is uncovered, yet the earlier span was
 * never read. Whether a window was cut is therefore decided by its requested
 * start (`from`) against `covers_from`, not by the buckets that came back.
 *
 * A returned point that predates `covers_from` is still a gap — a bucket can be
 * aligned before the requested start — so that check is kept alongside the rule.
 */

export type RetentionWindow = {
  /** The requested window start, as the read echoed it. */
  from: string
  /** Where retention begins, when the read reports a floor. */
  coversFrom: string | null
}

/** True when the requested window starts before retention begins. */
export function startsBeforeRetention(window: RetentionWindow | null | undefined): boolean {
  if (!window?.coversFrom) return false
  const from = Date.parse(window.from)
  const covers = Date.parse(window.coversFrom)
  return Number.isFinite(from) && Number.isFinite(covers) && covers > from
}

/**
 * True when a series has a retention gap: its window starts before retention,
 * or a point that came back still predates `covers_from`.
 */
export function hasRetentionGap(
  window: RetentionWindow | null | undefined,
  returned: ReadonlyArray<{ covered: boolean }> = [],
): boolean {
  return startsBeforeRetention(window) || returned.some((point) => !point.covered)
}
