import type { ProposedAuditEntry } from "@/lib/v2-contracts"

/**
 * Labelled fixtures for the proposed audit contract.
 *
 * Two entries from the Audit log board: a retention job tombstoning a memory and a
 * directive promotion. Redacted fields are named as paths, never as values. The
 * rows are the canonical `audit-content.ts` shape, so this fixture and the
 * preview fixture in `audit-preview.ts` parse against the same schema. No real
 * tenant data.
 */
export const auditEntriesFixture: ProposedAuditEntry[] = [
  {
    event_id: "evt_61a0c5",
    at: "2026-11-24T03:00:07Z",
    actor: {
      display: "retention worker",
      kind: "system",
    },
    action: "retention.tombstone_memory",
    action_namespace: "retention",
    target: {
      type: "memory",
      id: "mem_4f81be07",
      name: "refund policy note",
    },
    outcome: "applied",
    detail: "reason: retention window elapsed",
    redaction_count: 2,
    redacted_fields: ["source_excerpt", "content.pii"],
    evidence: "certified",
    request_id: "ret_20261124_0300",
    event_href: "/audit/events/evt_61a0c5",
    object_href: "/audit/objects/memory/mem_4f81be07",
  },
  {
    event_id: "evt_5b29d1",
    at: "2026-11-20T09:12:00Z",
    actor: {
      display: "owner",
      kind: "person",
    },
    action: "directive.promote",
    action_namespace: "directive",
    target: {
      type: "directive",
      id: "dir_support_concierge",
      name: "Support Concierge v14",
    },
    outcome: "applied",
    detail: "promoted v13 → v14",
    redaction_count: 0,
    redacted_fields: [],
    evidence: "certified",
    request_id: "req_20261120_0912",
    event_href: "/audit/events/evt_5b29d1",
    object_href: "/audit/objects/directive/dir_support_concierge",
  },
]
