import { z } from "zod"

import { ProposedContentMode, ProposedId, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves conversation turns or message content yet.
 *
 * `operator.sessions.read.v1` carries counts, status and latency; it does not
 * carry what was said. This module is what a transcript needs, including the
 * capture-policy fields that decide whether content exists to show.
 */

export const ProposedMessageRole = z.enum(["system", "user", "assistant", "tool"])

export const ProposedRedaction = z.object({
  /** Field path inside the message that was redacted, e.g. `content.pii.email`. */
  path: z.string().min(1),
  rule: z.string().min(1),
  count: z.number().int().nonnegative(),
})

export type ProposedRedaction = z.infer<typeof ProposedRedaction>

export const ProposedConversationMessage = z.object({
  message_id: ProposedId,
  role: ProposedMessageRole,
  /** Empty when the capture policy did not store content. */
  content: z.string(),
  /** True when `content` is the full captured text, false when metadata only. */
  content_captured: z.boolean(),
  token_count: z.number().int().nonnegative(),
  created_at: ProposedTimestamp,
  redactions: z.array(ProposedRedaction),
})

export type ProposedConversationMessage = z.infer<typeof ProposedConversationMessage>

export const ProposedRetrievalRef = z.object({
  memory_id: ProposedId,
  rank: z.number().int().positive(),
  score: z.number().min(0).max(1),
  /** Whether this retrieval was injected into the prompt. */
  injected: z.boolean(),
})

export const ProposedToolCall = z.object({
  tool_call_id: ProposedId,
  name: z.string().min(1),
  status: z.enum(["ok", "error"]),
  duration_ms: z.number().nonnegative(),
})

export const ProposedConversationTurn = z.object({
  turn_id: ProposedId,
  index: z.number().int().nonnegative(),
  started_at: ProposedTimestamp,
  latency_ms: z.number().nonnegative(),
  status: z.enum(["completed", "active", "errored", "abandoned"]),
  messages: z.array(ProposedConversationMessage),
  retrievals: z.array(ProposedRetrievalRef),
  tool_calls: z.array(ProposedToolCall),
  /** Run this turn resolved to, when the ledger has one. */
  run_id: ProposedId.nullable(),
})

export type ProposedConversationTurn = z.infer<typeof ProposedConversationTurn>

export const ProposedConversation = z.object({
  session_id: ProposedId,
  agent_id: ProposedId,
  content_mode: ProposedContentMode,
  /** The effective policy: org default unless the agent overrides it. */
  capture_audited: z.boolean(),
  turns: z.array(ProposedConversationTurn),
})

export type ProposedConversation = z.infer<typeof ProposedConversation>
