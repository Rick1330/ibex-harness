import { z } from "zod"

import { ProposedId, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves audit entries for the console yet.
 *
 * The audit surface is preview; `operator.evidence.deletions.v1` covers deletion
 * evidence, not the operator action log this table shows.
 */

export const ProposedAuditActor = z.object({
  actor_id: ProposedId,
  /** `owner`, `admin`, `member`, `system`, or `key`. */
  role: z.enum(["owner", "admin", "member", "system", "key"]),
  display: z.string().min(1),
})

export const ProposedAuditEntry = z.object({
  event_id: ProposedId,
  at: ProposedTimestamp,
  actor: ProposedAuditActor,
  /** Stable verb, e.g. `retention.tombstone_memory`. */
  action: z.string().min(1),
  object_type: z.enum(["memory", "session", "directive", "key", "policy", "setting"]),
  object_id: ProposedId.nullable(),
  /** Idempotency key, so a retried action shows once. */
  request_id: ProposedId.nullable(),
  outcome: z.enum(["applied", "rejected", "noop"]),
  redaction_count: z.number().int().nonnegative(),
  /** Field paths that were redacted, never the values. */
  redacted_fields: z.array(z.string()),
})

export type ProposedAuditEntry = z.infer<typeof ProposedAuditEntry>
