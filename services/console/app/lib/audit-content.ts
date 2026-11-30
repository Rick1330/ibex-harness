import { z } from "zod"

import { useSurfaceData } from "@/lib/surface-data"
import {
  AUDIT_EVIDENCE_LABELS,
  AUDIT_RESULT_LABELS,
  auditObjectHref,
  auditTargetHref,
  type AuditEvent,
  auditEvents,
} from "@/lib/audit-preview"

/**
 * The audit log's proposed read (plan D1/D2).
 *
 * The `audit` surface is a design-only preview: no route serves operator audit
 * entries, so `SURFACES.audit.availability` is `preview` and the seam returns the
 * fixture synchronously. This module is the only place that hands the recorded
 * preview events to a component, and it types them against the proposed
 * contract a served route would publish.
 *
 * The board's Hash column is deliberately absent from the contract: the recorded
 * event set carries no per-entry hash, and a chain hash belongs to the integrity
 * view, not to each row. A page that shows the column must render it as
 * `IxNotExposed`, never as a plausible digest.
 */

/** The contract a served audit-log route would be published under. */
export const PROPOSED_AUDIT_CONTRACT = "operator.audit.list.v1"

export const ProposedAuditActor = z.object({
  display: z.string().min(1),
  /** `person`, `service`, `policy`, `system`, `relay`, `api_key`. */
  kind: z.string().min(1),
})

export const ProposedAuditLogRow = z.object({
  event_id: z.string().min(1),
  at: z.string().min(1),
  actor: ProposedAuditActor,
  action: z.string().min(1),
  /** The action's namespace, e.g. `memory` in `memory.tombstone`. */
  action_namespace: z.string().min(1),
  target: z.object({
    type: z.string().min(1),
    id: z.string().min(1),
    name: z.string().min(1),
  }),
  outcome: z.enum(["applied", "rejected", "retrying", "dead_lettered"]),
  /** Recorded detail, derived from the event's own fields — never a new claim. */
  detail: z.string().min(1),
  redaction_count: z.number().int().nonnegative(),
  redacted_fields: z.array(z.string()),
  evidence: z.enum(["certified", "sampled", "partial", "missing"]),
  request_id: z.string().min(1),
  event_href: z.string().min(1),
  object_href: z.string().nullable(),
})

export const ProposedAuditLog = z.object({
  entries: z.array(ProposedAuditLogRow),
  total: z.number().int().nonnegative(),
})

export type ProposedAuditLogRow = z.infer<typeof ProposedAuditLogRow>
export type ProposedAuditLog = z.infer<typeof ProposedAuditLog>

/**
 * The row's Detail cell, projected from fields the record already holds.
 *
 * A recorded `reason` wins, then a recorded diff summary, then the policy
 * decision, then the outcome and evidence labels. Every branch reads a field; no
 * branch composes a sentence about something the record does not say.
 */
export function auditDetail(event: AuditEvent): string {
  const body = event.request.body
  const reason = body && typeof body.reason === "string" ? body.reason : null
  if (reason) return `reason: ${reason}`
  const summary = event.diff?.summaries[0]
  if (summary) return summary
  if (event.policy) return `${event.policy.decision} · ${event.policy.ruleId}@${event.policy.ruleRevision}`
  return `${AUDIT_RESULT_LABELS[event.result]} · ${AUDIT_EVIDENCE_LABELS[event.evidence]} evidence`
}

function namespaceOf(action: string): string {
  const [head] = action.split(".")
  return head && head.length > 0 ? head : action
}

export function toAuditRow(event: AuditEvent): ProposedAuditLogRow {
  return {
    event_id: event.id,
    at: event.at,
    actor: { display: event.actor.name, kind: event.actor.type },
    action: event.action,
    action_namespace: namespaceOf(event.action),
    target: { type: event.target.type, id: event.target.id, name: event.target.name },
    outcome: event.result,
    detail: auditDetail(event),
    redaction_count: event.request.redactions.length,
    redacted_fields: event.request.redactions.map((redaction) => redaction.field),
    evidence: event.evidence,
    request_id: event.requestId,
    event_href: `/audit/events/${event.id}`,
    object_href: auditTargetHref(event.target) ?? auditObjectHref(event.target.type, event.target.id),
  }
}

const auditLogFixture: ProposedAuditLog = ProposedAuditLog.parse({
  entries: auditEvents.map(toAuditRow),
  total: auditEvents.length,
})

/**
 * The audit log through the seam. The surface is preview, so the seam resolves
 * the fixture synchronously and reports `fixture`; it never attempts a live read
 * and the page renders the "Preview · fixtures" marker from that status.
 */
export function useProposedAuditLog() {
  return useSurfaceData<ProposedAuditLog>({
    surfaceKey: "audit",
    cacheKey: "audit-log",
    readLive: async () => {
      throw new Error("The audit log is not part of a served contract yet.")
    },
    fixture: auditLogFixture,
  })
}

/** Exported for the unit tests: the fixture must parse against its contract. */
export function parseAuditLogFixture(): ProposedAuditLog {
  return ProposedAuditLog.parse(auditLogFixture)
}
