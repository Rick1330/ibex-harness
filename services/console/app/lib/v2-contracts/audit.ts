import type { ProposedAuditLogRow as CanonicalAuditLogRow } from "@/lib/audit-content"

/**
 * PROPOSED CONTRACT — no route serves audit entries for the console yet.
 *
 * The audit surface is preview; `operator.evidence.deletions.v1` covers deletion
 * evidence, not the operator action log this table shows.
 *
 * The single shape lives in `@/lib/audit-content` — the richer board-37 row
 * (action, actor, target, detail, evidence, redactions, hrefs). This module only
 * re-exports it so the proposed-contract layer keeps one import path and the two
 * former shapes cannot drift apart again.
 */
export {
  ProposedAuditActor,
  ProposedAuditLog,
  ProposedAuditLogRow,
} from "@/lib/audit-content"

/** The board-37 audit row under the proposed-contract layer's original name. */
export type ProposedAuditEntry = CanonicalAuditLogRow
