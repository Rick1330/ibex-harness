import { useSurfaceData, type SurfaceData } from "./surface-data"
import { driftComparison, driftSignals, type DriftComparison, type DriftSignal } from "./drift-preview"

/**
 * The Drift read (board 42). No drift route is served, so the preview surface
 * renders the labelled fixture through the seam and issues no request.
 */
export type DriftPreviewData = {
  comparison: DriftComparison
  signals: DriftSignal[]
}

export const driftPreviewFixture: DriftPreviewData = {
  comparison: driftComparison,
  signals: driftSignals,
}

function readDriftLive(): Promise<DriftPreviewData> {
  return Promise.reject(new Error("No operator drift route is served for this surface."))
}

export function useDriftPreview(): SurfaceData<DriftPreviewData> {
  return useSurfaceData<DriftPreviewData>({
    surfaceKey: "drift",
    readLive: readDriftLive,
    fixture: driftPreviewFixture,
  })
}
