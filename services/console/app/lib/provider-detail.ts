import type { ProviderHealth, ProviderModelRow } from "@/lib/provider-content"

/**
 * Presentation helpers for board 45.
 *
 * Pure: filtering, labels and tones only. The page prints a health word next to a
 * tone everywhere, so a row is never distinguished by colour alone.
 */

export const PROVIDER_HEALTH_LABELS: Record<ProviderHealth, string> = {
  healthy: "healthy",
  degraded: "degraded",
  down: "down",
}

export const PROVIDER_HEALTH_TONES: Record<ProviderHealth, "ok" | "warn" | "crit"> = {
  healthy: "ok",
  degraded: "warn",
  down: "crit",
}

export type ProviderRowView = {
  id: string
  providerId: string
  /** "openai · gpt-4.1" as the board renders the pair. */
  label: string
  roles: string
  agentsLabel: string
  requestsLabel: string
  latencyLabel: string
  errorLabel: string
  health: ProviderHealth
  healthLabel: string
  healthTone: "ok" | "warn" | "crit"
}

export function providerRowView(row: ProviderModelRow): ProviderRowView {
  return {
    id: row.id,
    providerId: row.providerId,
    label: `${row.provider} · ${row.model}`,
    roles: row.roles,
    agentsLabel: String(row.agents),
    requestsLabel: row.requests24h.toLocaleString("en-US"),
    latencyLabel: `${(row.p95Ms / 1000).toFixed(1)} s`,
    errorLabel: `${row.errorRatePercent}%`,
    health: row.health,
    healthLabel: PROVIDER_HEALTH_LABELS[row.health],
    healthTone: PROVIDER_HEALTH_TONES[row.health],
  }
}

export function providerRowViews(rows: ProviderModelRow[]): ProviderRowView[] {
  return rows.map(providerRowView)
}

/** Filter by free text over the provider, model and role line, and by health. */
export function filterProviderRows(
  rows: ProviderModelRow[],
  options: { q: string; healths: ProviderHealth[] },
): ProviderModelRow[] {
  const needle = options.q.trim().toLowerCase()
  return rows.filter((row) => {
    if (options.healths.length > 0 && !options.healths.includes(row.health)) return false
    if (!needle) return true
    return `${row.provider} ${row.model} ${row.roles} ${row.id}`.toLowerCase().includes(needle)
  })
}

/** Board grid: 3% at the top down to 0%. */
export const PROVIDER_ERROR_Y_TICKS = [
  { value: 3, label: "3%" },
  { value: 2, label: "2%" },
  { value: 1, label: "1%" },
  { value: 0, label: "0%" },
]

export const PROVIDER_X_TICKS = ["09:00", "15:00", "21:00", "03:00", "09:00"]

export function providerErrorLabel(series: { model: string; seriesPercent: number[]; alertThresholdPercent: number }): string {
  const peak = series.seriesPercent.reduce((max, value) => Math.max(max, value), 0)
  return `Error rate for ${series.model} over the last 24 hours: ${series.seriesPercent.length} hourly buckets, peak ${peak.toFixed(1)} percent, against an alert threshold of ${series.alertThresholdPercent} percent.`
}

export function providerCredentialLabel(credential: "present" | "absent"): string {
  return credential === "present" ? "present" : "absent"
}

export function providerRateLimitLabel(rateLimitState: "ok" | "throttled"): string {
  return rateLimitState === "ok" ? "within limit" : "throttled"
}
