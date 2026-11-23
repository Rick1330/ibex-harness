import { z } from "zod"

import { ProposedContentMode, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves the console chrome state yet.
 *
 * The top bar shows the effective content mode, the time range and the org/role,
 * and the cost figures need a cost read. The org default (`metadata_only`) and the
 * redaction/audit rules are documented, but no endpoint returns them, so the chip
 * renders a `fixture` resolution and says so in its menu.
 */

export const ProposedContentModeState = z.object({
  /** Org default; `metadata_only` unless an operator changes it. */
  org_default: ProposedContentMode,
  /** Per-agent overrides keyed by agent id. */
  agent_overrides: z.record(z.string(), ProposedContentMode),
  /** True when a reveal is written to the audit log. */
  reveal_audited: z.boolean(),
  /** True when PII is redacted before storage. */
  pii_redacted: z.boolean(),
})

export type ProposedContentModeState = z.infer<typeof ProposedContentModeState>

export const ProposedTimeRangeState = z.object({
  preset: z.enum(["15m", "1h", "24h", "7d", "30d", "custom"]),
  from: ProposedTimestamp,
  to: ProposedTimestamp,
  timezone: z.enum(["utc", "local"]),
  /** Live tail pins the window end to now. */
  live: z.boolean(),
})

export type ProposedTimeRangeState = z.infer<typeof ProposedTimeRangeState>

export const ProposedCost = z.object({
  /** Minor units of the billing currency, so no float rounding enters the UI. */
  micros: z.number().int().nonnegative(),
  currency: z.string().length(3),
  /** Cost per 1M tokens, for the "explain the number" line. */
  input_per_million_micros: z.number().int().nonnegative(),
  output_per_million_micros: z.number().int().nonnegative(),
})

export type ProposedCost = z.infer<typeof ProposedCost>
