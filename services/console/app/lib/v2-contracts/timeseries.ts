import { z } from "zod"

import { ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves a timeseries yet.
 *
 * The design's charts (sessions over time, latency, spend) need bucketed series
 * with an explicit unit, a bucket width and whether the bucket is complete. None
 * of that is in the current read models.
 */

export const ProposedSeriesUnit = z.enum(["runs", "tokens", "ms", "usd", "count"])

export const ProposedSeriesPoint = z.object({
  /** Bucket start. */
  at: ProposedTimestamp,
  value: z.number().nonnegative(),
  /** False for the still-open bucket at the end of the window. */
  complete: z.boolean(),
})

export type ProposedSeriesPoint = z.infer<typeof ProposedSeriesPoint>

export const ProposedSeries = z.object({
  key: z.string().min(1),
  label: z.string().min(1),
  unit: ProposedSeriesUnit,
  /** Bucket width, e.g. `1h`. */
  bucket: z.string().min(1),
  points: z.array(ProposedSeriesPoint),
})

export type ProposedSeries = z.infer<typeof ProposedSeries>

export const ProposedTimeseries = z.object({
  from: ProposedTimestamp,
  to: ProposedTimestamp,
  /** True when the series is downsampled; the chart must say so. */
  sampled: z.boolean(),
  series: z.array(ProposedSeries),
})

export type ProposedTimeseries = z.infer<typeof ProposedTimeseries>
