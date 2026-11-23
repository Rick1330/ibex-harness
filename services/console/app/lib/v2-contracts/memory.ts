import { z } from "zod"

import { ProposedContentMode, ProposedId, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves memory content, events or retrieval lists yet.
 *
 * `operator.memories.read.v1` carries classification, lifecycle and counters; it
 * does not carry the remembered text, the event history or the retrieval list.
 */

export const ProposedMemoryKind = z.enum(["factual", "preference", "behavioral", "episodic", "procedural"])

export const ProposedMemoryState = z.enum([
  "active",
  "quarantined",
  "superseded",
  "merged_into",
  "archived",
  "deleted",
])

export const ProposedMemoryEventType = z.enum(["extracted", "inserted", "updated", "merged", "quarantined", "deleted"])

export const ProposedMemoryContent = z.object({
  memory_id: ProposedId,
  kind: ProposedMemoryKind,
  state: ProposedMemoryState,
  /** Empty when the capture policy did not store content. */
  content: z.string(),
  content_captured: z.boolean(),
  content_mode: ProposedContentMode,
  /** True when the text was quarantined as untrusted at write time (spec §5.5). */
  quarantined_for_injection: z.boolean(),
  confidence: z.number().min(0).max(1),
  created_at: ProposedTimestamp,
  updated_at: ProposedTimestamp,
  redactions: z.array(
    z.object({
      path: z.string().min(1),
      rule: z.string().min(1),
      count: z.number().int().nonnegative(),
    }),
  ),
})

export type ProposedMemoryContent = z.infer<typeof ProposedMemoryContent>

export const ProposedMemoryEvent = z.object({
  event_id: ProposedId,
  memory_id: ProposedId,
  type: ProposedMemoryEventType,
  at: ProposedTimestamp,
  /** Session or run that caused the event, when known. */
  origin_session_id: ProposedId.nullable(),
  origin_run_id: ProposedId.nullable(),
  note: z.string().nullable(),
})

export type ProposedMemoryEvent = z.infer<typeof ProposedMemoryEvent>

export const ProposedRetrieval = z.object({
  retrieval_id: ProposedId,
  memory_id: ProposedId,
  session_id: ProposedId,
  turn_index: z.number().int().nonnegative(),
  at: ProposedTimestamp,
  rank: z.number().int().positive(),
  score: z.number().min(0).max(1),
  injected: z.boolean(),
  tokens: z.number().int().nonnegative(),
})

export type ProposedRetrieval = z.infer<typeof ProposedRetrieval>

export const ProposedMemoryLineage = z.object({
  memory_id: ProposedId,
  /** The memory this one replaced, when it was an update. */
  supersedes: ProposedId.nullable(),
  /** The memory this one was merged into, when it was merged. */
  merged_into: ProposedId.nullable(),
  events: z.array(ProposedMemoryEvent),
})

export type ProposedMemoryLineage = z.infer<typeof ProposedMemoryLineage>
