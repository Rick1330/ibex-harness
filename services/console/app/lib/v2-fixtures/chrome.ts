import type { ProposedContentModeState, ProposedCost, ProposedTimeRangeState } from "@/lib/v2-contracts"

/**
 * Labelled fixtures for the proposed chrome contracts.
 *
 * The org default is `metadata_only`; Support Concierge carries the documented
 * `full_content` override, and reveals are audited with PII redacted. The time
 * range is the default 24-hour UTC window with the live tail off, because no
 * stream is connected. No real tenant data.
 */
export const contentModeStateFixture: ProposedContentModeState = {
  org_default: "metadata_only",
  agent_overrides: {
    agt_support_concierge: "full_content",
  },
  reveal_audited: true,
  pii_redacted: true,
}

export const timeRangeStateFixture: ProposedTimeRangeState = {
  preset: "24h",
  from: "2026-11-23T12:00:00Z",
  to: "2026-11-24T12:00:00Z",
  timezone: "utc",
  live: false,
}

export const costFixture: ProposedCost = {
  micros: 1_842_500,
  currency: "USD",
  input_per_million_micros: 150_000,
  output_per_million_micros: 600_000,
}
