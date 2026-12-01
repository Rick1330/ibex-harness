import type { ProposedConversation } from "@/lib/v2-contracts"

/**
 * Labelled fixture for the proposed conversation contract.
 *
 * Support Concierge runs with the documented `full_content` agent override, so the
 * transcript has text; the second user message carries redactions, which is the
 * audited reveal path rather than a clean read. Values and identifiers come from
 * the design boards. No real tenant data.
 */
export const conversationFixture: ProposedConversation = {
  session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
  agent_id: "agt_support_concierge",
  content_mode: "full_content",
  capture_audited: true,
  turns: [
    {
      turn_id: "trn_7c3f9e21_1",
      index: 0,
      started_at: "2026-11-24T11:41:02Z",
      latency_ms: 1_850,
      status: "completed",
      run_id: "run_77b031",
      messages: [
        {
          message_id: "msg_7c3f9e21_1",
          role: "system",
          content: "You are Support Concierge. Answer order questions from the order record.",
          content_captured: true,
          token_count: 42,
          created_at: "2026-11-24T11:41:02Z",
          redactions: [],
        },
        {
          message_id: "msg_7c3f9e21_2",
          role: "user",
          content: "Where is my order #48213? It was due Friday.",
          content_captured: true,
          token_count: 18,
          created_at: "2026-11-24T11:41:03Z",
          redactions: [],
        },
        {
          message_id: "msg_7c3f9e21_3",
          role: "assistant",
          content: "Order #48213 left the depot on Thursday and is out for delivery.",
          content_captured: true,
          token_count: 21,
          created_at: "2026-11-24T11:41:04Z",
          redactions: [],
        },
      ],
      retrievals: [
        {
          memory_id: "mem_d2f79fa2",
          rank: 1,
          score: 0.91,
          injected: true,
        },
      ],
      tool_calls: [
        {
          tool_call_id: "tool_7c3f9e21_1",
          name: "lookup_order",
          status: "ok",
          duration_ms: 320,
        },
      ],
    },
    {
      turn_id: "trn_7c3f9e21_2",
      index: 1,
      started_at: "2026-11-24T11:42:10Z",
      latency_ms: 1_120,
      status: "completed",
      run_id: "run_77b032",
      messages: [
        {
          message_id: "msg_7c3f9e21_4",
          role: "user",
          content: "Reroute it to my office, 14 Bridge Street, and email me at jane@example.com.",
          content_captured: true,
          token_count: 24,
          created_at: "2026-11-24T11:42:10Z",
          redactions: [
            {
              path: "content.pii.email",
              rule: "presidio.email",
              count: 1,
            },
            {
              path: "content.pii.address",
              rule: "presidio.location",
              count: 1,
            },
          ],
        },
        {
          message_id: "msg_7c3f9e21_5",
          role: "assistant",
          content: "Rerouted to the office address. The carrier will confirm by 16:00.",
          content_captured: true,
          token_count: 16,
          created_at: "2026-11-24T11:42:11Z",
          redactions: [],
        },
      ],
      retrievals: [
        {
          memory_id: "mem_d2f79fa2",
          rank: 1,
          score: 0.88,
          injected: true,
        },
        {
          memory_id: "mem_a41c07e5",
          rank: 2,
          score: 0.62,
          injected: false,
        },
      ],
      tool_calls: [
        {
          tool_call_id: "tool_7c3f9e21_2",
          name: "reroute_parcel",
          status: "ok",
          duration_ms: 410,
        },
      ],
    },
  ],
}
