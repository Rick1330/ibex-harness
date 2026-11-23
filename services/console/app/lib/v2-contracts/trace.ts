import { z } from "zod"

import { ProposedId, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves a trace payload yet.
 *
 * `operator.traces.get.v1` returns trace metadata; the span payload needed to
 * draw a waterfall is not part of it.
 */

export const ProposedSpanKind = z.enum(["llm", "retrieval", "tool", "policy", "internal"])

export const ProposedSpan = z.object({
  span_id: ProposedId,
  parent_id: ProposedId.nullable(),
  name: z.string().min(1),
  kind: ProposedSpanKind,
  /** Milliseconds from the start of the trace. */
  start_ms: z.number().nonnegative(),
  duration_ms: z.number().nonnegative(),
  status: z.enum(["ok", "error"]),
  attributes: z.record(z.string(), z.string()),
})

export type ProposedSpan = z.infer<typeof ProposedSpan>

export const ProposedTracePayload = z.object({
  trace_id: ProposedId,
  run_id: ProposedId,
  session_id: ProposedId.nullable(),
  started_at: ProposedTimestamp,
  duration_ms: z.number().nonnegative(),
  spans: z.array(ProposedSpan),
  /** Token and cost accounting for the run. */
  usage: z.object({
    tokens_in: z.number().int().nonnegative(),
    tokens_out: z.number().int().nonnegative(),
    cost_micros: z.number().int().nonnegative(),
  }),
})

export type ProposedTracePayload = z.infer<typeof ProposedTracePayload>
