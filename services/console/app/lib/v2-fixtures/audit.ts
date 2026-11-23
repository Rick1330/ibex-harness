import type { ProposedAuditEntry } from "@/lib/v2-contracts"

/**
 * Labelled fixtures for the proposed audit contract.
 *
 * Two entries from the Audit log board: a retention job tombstoning a memory and a
 * directive promotion. Redacted fields are named as paths, never as values. No real
 * tenant data.
 */
export const auditEntriesFixture: ProposedAuditEntry[] = [
  {
    event_id: "evt_61a0c5",
    at: "2026-11-24T03:00:07Z",
    actor: {
      actor_id: "actor_system_retention",
      role: "system",
      display: "retention worker",
    },
    action: "retention.tombstone_memory",
    object_type: "memory",
    object_id: "mem_4f81be07",
    request_id: "ret_20261124_0300",
    outcome: "applied",
    redaction_count: 2,
    redacted_fields: ["source_excerpt", "content.pii"],
  },
  {
    event_id: "evt_5b29d1",
    at: "2026-11-20T09:12:00Z",
    actor: {
      actor_id: "actor_owner_helio",
      role: "owner",
      display: "owner",
    },
    action: "directive.promote",
    object_type: "directive",
    object_id: "dir_support_concierge",
    request_id: "req_20261120_0912",
    outcome: "applied",
    redaction_count: 0,
    redacted_fields: [],
  },
]
