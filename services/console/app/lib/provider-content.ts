import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"

/**
 * The Providers surface, board 45.
 *
 * `operator.providers.read.v1` is the intended contract. `shared/operator/surfaces.ts`
 * records `/providers` as a platform-tier preview with no served route, so the
 * page reads a labelled fixture through the seam and nothing is fetched.
 *
 * Two shapes live here:
 * - the board's table row is a *provider and model* pair with the agents that use
 *   it and its 24-hour traffic, which is what the board's columns show;
 * - the selected row's readout adds the configuration facts the board has no room
 *   for — credential presence (never a secret, never even a prefix), the routing
 *   role and fallback, and the rate-limit state. Those are marked as a proposed
 *   contract in the drawer because the board does not draw them.
 */

export const PROVIDERS_SURFACE_KEY = "providers" as const
export const PROVIDERS_CONTRACT = "operator.providers.read.v1"

export type ProviderHealth = "healthy" | "degraded" | "down"

export type ProviderModelRow = {
  id: string
  /** Provider id, which is what the URL selects (`?provider=openai`). */
  providerId: string
  provider: string
  model: string
  /** What the model is used for, rendered under its name. */
  roles: string
  agents: number
  requests24h: number
  p95Ms: number
  errorRatePercent: number
  health: ProviderHealth
}

export type ProviderReadout = {
  providerId: string
  /** Presence only. The console never requests or renders credential material. */
  credential: "present" | "absent"
  credentialScope: string
  rotationDueAt: string | null
  rateLimitState: "ok" | "throttled"
  rateLimitRpm: number
  rateLimitUsedPercent: number
  routingRole: "primary" | "fallback" | "secondary" | "standby"
  routingFallback: string | null
  endpoint: string
  region: string
}

export type ProviderErrorSeries = {
  provider: string
  model: string
  /** Error rate per hour for the last 24 hours, oldest first, in percent. */
  seriesPercent: number[]
  alertThresholdPercent: number
  windowStart: string
  windowEnd: string
}

export type ProvidersSurface = {
  models: ProviderModelRow[]
  readouts: Record<string, ProviderReadout>
  errorSeries: ProviderErrorSeries
  observedAt: string
}

/** Shape of the board's chart, downsampled from its 96 quarter-hour points to 24 hours. */
const GEMINI_ERROR_HOURLY = [
  2.19, 2.27, 2.43, 2.21, 1.91, 1.71, 1.48, 1.55, 1.72, 2.03, 2.12, 2.17, 2.19, 2.13, 1.81, 1.67, 1.34,
  1.58, 1.87, 2.08, 2.37, 2.32, 2.23, 1.76,
]

export const PROVIDERS_FIXTURE: ProvidersSurface = {
  models: [
    {
      id: "openai/gpt-4.1",
      providerId: "openai",
      provider: "openai",
      model: "gpt-4.1",
      roles: "chat, extraction fallback",
      agents: 3,
      requests24h: 4210,
      p95Ms: 3100,
      errorRatePercent: 0.8,
      health: "healthy",
    },
    {
      id: "openai/gpt-4.1-mini",
      providerId: "openai",
      provider: "openai",
      model: "gpt-4.1-mini",
      roles: "extraction, triage",
      agents: 2,
      requests24h: 6880,
      p95Ms: 2200,
      errorRatePercent: 0.5,
      health: "healthy",
    },
    {
      id: "anthropic/claude-sonnet-5-5",
      providerId: "anthropic",
      provider: "anthropic",
      model: "claude-sonnet-5-5",
      roles: "refund review",
      agents: 1,
      requests24h: 1490,
      p95Ms: 3900,
      errorRatePercent: 1.4,
      health: "healthy",
    },
    {
      id: "google/gemini-2.5-flash",
      providerId: "google",
      provider: "google",
      model: "gemini-2.5-flash",
      roles: "billing",
      agents: 1,
      requests24h: 1120,
      p95Ms: 1800,
      errorRatePercent: 2.9,
      health: "degraded",
    },
  ],
  readouts: {
    openai: {
      providerId: "openai",
      credential: "present",
      credentialScope: "inference",
      rotationDueAt: "2026-11-17T09:20:00Z",
      rateLimitState: "ok",
      rateLimitRpm: 10000,
      rateLimitUsedPercent: 42,
      routingRole: "primary",
      routingFallback: "anthropic",
      endpoint: "api.openai.com/v1",
      region: "us-east",
    },
    anthropic: {
      providerId: "anthropic",
      credential: "present",
      credentialScope: "inference",
      rotationDueAt: "2026-10-19T12:00:00Z",
      rateLimitState: "ok",
      rateLimitRpm: 4000,
      rateLimitUsedPercent: 31,
      routingRole: "fallback",
      routingFallback: "google",
      endpoint: "api.anthropic.com/v1",
      region: "us-east",
    },
    google: {
      providerId: "google",
      // The board's degraded model is degrading because of error rate, not a
      // missing credential; the readout says which one is true.
      credential: "present",
      credentialScope: "inference",
      rotationDueAt: "2026-11-23T07:00:00Z",
      rateLimitState: "throttled",
      rateLimitRpm: 2000,
      rateLimitUsedPercent: 88,
      routingRole: "secondary",
      routingFallback: "anthropic",
      endpoint: "generativelanguage.googleapis.com",
      region: "global",
    },
  },
  errorSeries: {
    provider: "google",
    model: "gemini-2.5-flash",
    seriesPercent: GEMINI_ERROR_HOURLY,
    alertThresholdPercent: 1.5,
    windowStart: "2026-11-01T09:00:00Z",
    windowEnd: "2026-11-02T09:00:00Z",
  },
  observedAt: "2026-11-02T09:00:00Z",
}

/**
 * The read a served route would perform. No route is served, so it throws; the
 * seam never calls it while the registry says `preview`.
 */
export async function readLiveProvidersSurface(): Promise<ProvidersSurface> {
  throw new Error(`${PROVIDERS_CONTRACT} is design-only: no operator route is served for provider manifests.`)
}

export function useProvidersSurface(): SurfaceData<ProvidersSurface> {
  return useSurfaceData<ProvidersSurface>({
    surfaceKey: PROVIDERS_SURFACE_KEY,
    readLive: readLiveProvidersSurface,
    fixture: PROVIDERS_FIXTURE,
  })
}

export function providerReadout(surface: ProvidersSurface, providerId: string): ProviderReadout | null {
  return surface.readouts[providerId] ?? null
}

export function providerRowsFor(surface: ProvidersSurface, providerId: string): ProviderModelRow[] {
  return surface.models.filter((row) => row.providerId === providerId)
}

/** Distinct providers in use, for the panel's sub count. */
export function providerCount(surface: ProvidersSurface): number {
  return new Set(surface.models.map((row) => row.providerId)).size
}
