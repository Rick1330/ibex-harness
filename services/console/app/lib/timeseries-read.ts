import type { OperatorTimeseries, TimeseriesMetric } from "~~/shared/operator/contracts"
import { serializeLiveTimeseriesQuery } from "~~/shared/operator/timeseries-query"
import type { SurfaceKey } from "~~/shared/operator/surfaces"
import { readOperatorRoute } from "@/composables/useOperatorData"
import { useSurfaceData, type SurfaceDataStatus, type SurfaceSource } from "@/lib/surface-data"

/**
 * One live `operator.timeseries.read.v1` read, through the surface seam.
 *
 * The seam is asked for the surface's real availability, so a failed read
 * resolves as `unavailable` with `data: null`; there is no fixture fallback and
 * a panel renders the refusal instead. A caller that has no reader-selected
 * range gets the last 24 hours. A caller that has one sends only the bounds the
 * reader set: the route fills a missing `to` with now and a missing `from` with
 * `to - 24h`, so a half-filled range never silently becomes a different window.
 * Neither the bucket nor a downsampling policy is invented here: the request
 * omits `bucket`, the API picks the width its retention can serve, and the
 * response states whether it sampled.
 */

export type TimeseriesWindow = { from?: string | null; to?: string | null }

export const DEFAULT_TIMESERIES_WINDOW_MS = 24 * 60 * 60 * 1000

/** The last 24 hours, ending at `now`. `now` is injected so tests stay deterministic. */
export function defaultTimeseriesWindow(now: number = Date.now()): { from: string; to: string } {
  return { from: new Date(now - DEFAULT_TIMESERIES_WINDOW_MS).toISOString(), to: new Date(now).toISOString() }
}

/**
 * The request params for one live read.
 *
 * The default window is used only when the caller has no window at all. A caller
 * that supplies one keeps it exactly: an absent bound is omitted so the route
 * applies its own default, which is what lets a chart follow the one bound a
 * reader set instead of switching to a different period.
 */
export function timeseriesQueryParams(
  metric: TimeseriesMetric,
  window: TimeseriesWindow | null,
): URLSearchParams {
  const resolved = window ?? defaultTimeseriesWindow()
  return serializeLiveTimeseriesQuery({
    metric,
    from: resolved.from ?? null,
    to: resolved.to ?? null,
    bucket: null,
  })
}

export type LiveTimeseries = {
  data: OperatorTimeseries | null
  status: SurfaceDataStatus
  pending: boolean
  reason: string | null
  source: SurfaceSource
  refresh: () => Promise<void>
}

export function useLiveTimeseries(options: {
  cacheKey: string
  surfaceKey: SurfaceKey
  metric: TimeseriesMetric
  /** The reader's window, or null to use the default last 24 hours. */
  window?: () => TimeseriesWindow | null
}): LiveTimeseries {
  const surface = useSurfaceData<OperatorTimeseries>({
    surfaceKey: options.surfaceKey,
    cacheKey: options.cacheKey,
    readLive: () => {
      const params = timeseriesQueryParams(options.metric, options.window?.() ?? null)
      return readOperatorRoute<OperatorTimeseries>(`/api/operator/timeseries?${params.toString()}`)
    },
    fixture: () => {
      throw new Error("The timeseries route is live; there is no fixture fallback.")
    },
  })

  return {
    get data(): OperatorTimeseries | null {
      return surface.data
    },
    get status(): SurfaceDataStatus {
      return surface.status
    },
    get pending(): boolean {
      return surface.pending
    },
    get reason(): string | null {
      return surface.reason
    },
    get source(): SurfaceSource {
      return surface.source
    },
    refresh: surface.refresh,
  }
}
