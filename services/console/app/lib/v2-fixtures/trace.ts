import type { ProposedTracePayload } from "@/lib/v2-contracts"

/**
 * Labelled fixture for the proposed trace payload.
 *
 * The span timing matches the waterfall on the Run detail board: 0–4.9 s, with the
 * provider call dominating and a retrieval and a tool call nested under it. No real
 * tenant data.
 */
export const tracePayloadFixture: ProposedTracePayload = {
  trace_id: "trace_7c3f9e21",
  run_id: "run_77b031",
  session_id: "7c3f9e21-4b8d-4a6e-9f01-2a3b4c5d6e7f",
  started_at: "2026-11-24T11:41:02Z",
  duration_ms: 4_900,
  usage: {
    tokens_in: 49_396,
    tokens_out: 1_180,
    cost_micros: 74_000,
  },
  spans: [
    {
      span_id: "spn_7c3f9e21_root",
      parent_id: null,
      name: "proxy.request",
      kind: "internal",
      start_ms: 0,
      duration_ms: 4_900,
      status: "ok",
      attributes: { route: "/v1/chat/completions" },
    },
    {
      span_id: "spn_7c3f9e21_ctx",
      parent_id: "spn_7c3f9e21_root",
      name: "context.assemble",
      kind: "retrieval",
      start_ms: 120,
      duration_ms: 210,
      status: "ok",
      attributes: { memories: "9", injected: "4", budget_tokens: "1200" },
    },
    {
      span_id: "spn_7c3f9e21_llm",
      parent_id: "spn_7c3f9e21_root",
      name: "provider.complete",
      kind: "llm",
      start_ms: 380,
      duration_ms: 4_300,
      status: "ok",
      attributes: { provider: "openai", model: "gpt-4.1-mini" },
    },
    {
      span_id: "spn_7c3f9e21_tool",
      parent_id: "spn_7c3f9e21_llm",
      name: "tool.lookup_order",
      kind: "tool",
      start_ms: 900,
      duration_ms: 320,
      status: "ok",
      attributes: { tool: "lookup_order", status: "ok" },
    },
    {
      span_id: "spn_7c3f9e21_policy",
      parent_id: "spn_7c3f9e21_llm",
      name: "policy.evaluate",
      kind: "policy",
      start_ms: 1_300,
      duration_ms: 40,
      status: "ok",
      attributes: { rules: "6", blocked: "0" },
    },
  ],
}
