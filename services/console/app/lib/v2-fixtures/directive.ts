import type { ProposedDirectiveBody, ProposedDirectiveDiff } from "@/lib/v2-contracts"

/**
 * Labelled fixtures for the proposed directive contracts.
 *
 * Support Concierge resolves to directive v14 at full injection; the diff is v13 to
 * v14. No real tenant data.
 */
export const directiveBodyFixture: ProposedDirectiveBody = {
  directive_id: "dir_support_concierge",
  agent_id: "agt_support_concierge",
  version: "v14",
  text: [
    "You are Support Concierge for Helio Commerce.",
    "Answer order questions from the order record, never from memory.",
    "Reroute parcels only when the customer asks for a different address.",
    "Never repeat an email address or a full postal address back to the customer.",
  ].join("\n"),
  text_captured: true,
  injection: "full",
  promoted_at: "2026-11-20T09:12:00Z",
  source: "operator",
}

export const directiveDiffFixture: ProposedDirectiveDiff = {
  directive_id: "dir_support_concierge",
  from_version: "v13",
  to_version: "v14",
  added: 1,
  removed: 1,
  lines: [
    { kind: "same", text: "You are Support Concierge for Helio Commerce.", left: 1, right: 1 },
    { kind: "same", text: "Answer order questions from the order record, never from memory.", left: 2, right: 2 },
    {
      kind: "removed",
      text: "Reroute parcels when the customer asks.",
      left: 3,
      right: null,
    },
    {
      kind: "added",
      text: "Reroute parcels only when the customer asks for a different address.",
      left: null,
      right: 3,
    },
    {
      kind: "added",
      text: "Never repeat an email address or a full postal address back to the customer.",
      left: null,
      right: 4,
    },
  ],
}
