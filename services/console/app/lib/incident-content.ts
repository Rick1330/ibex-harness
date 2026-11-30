import { useSurfaceData, type SurfaceData } from "./surface-data"
import { INCIDENT_OBSERVED_AT, incidents, type Incident } from "./incident-preview"

/**
 * The Incidents read (board 41). No incident response route is served, so the
 * preview surface renders the labelled fixture through the seam and issues no
 * request. A service that later serves this read replaces `readIncidentLive`.
 */
export type IncidentPreviewData = {
  observedAt: string
  incidents: Incident[]
}

export const incidentPreviewFixture: IncidentPreviewData = {
  observedAt: INCIDENT_OBSERVED_AT,
  incidents,
}

function readIncidentLive(): Promise<IncidentPreviewData> {
  return Promise.reject(new Error("No operator incident route is served for this surface."))
}

export function useIncidentPreview(): SurfaceData<IncidentPreviewData> {
  return useSurfaceData<IncidentPreviewData>({
    surfaceKey: "incidents",
    readLive: readIncidentLive,
    fixture: incidentPreviewFixture,
  })
}
