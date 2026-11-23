import { z } from "zod"

import { ProposedId, ProposedTimestamp } from "./common"

/**
 * PROPOSED CONTRACT — no route serves directive text or diffs yet.
 *
 * `operator.directives.read.v1` names versions and usage; `operator.directives.get.v1`
 * does not return the instruction body. A diff needs both bodies, so it is
 * proposed together with the text.
 */

export const ProposedDirectiveBody = z.object({
  directive_id: ProposedId,
  agent_id: ProposedId,
  version: z.string().min(1),
  /** Empty when the capture policy did not store the instruction text. */
  text: z.string(),
  text_captured: z.boolean(),
  /** `full` when the pointer names this version, `pinned` when an agent pins it. */
  injection: z.enum(["full", "pinned", "off"]),
  promoted_at: ProposedTimestamp.nullable(),
  source: z.enum(["operator", "agent", "import"]),
})

export type ProposedDirectiveBody = z.infer<typeof ProposedDirectiveBody>

export const ProposedDiffLine = z.object({
  kind: z.enum(["same", "added", "removed"]),
  text: z.string(),
  /** 1-based line number on each side, null where the line does not exist. */
  left: z.number().int().positive().nullable(),
  right: z.number().int().positive().nullable(),
})

export type ProposedDiffLine = z.infer<typeof ProposedDiffLine>

export const ProposedDirectiveDiff = z.object({
  directive_id: ProposedId,
  from_version: z.string().min(1),
  to_version: z.string().min(1),
  lines: z.array(ProposedDiffLine),
  added: z.number().int().nonnegative(),
  removed: z.number().int().nonnegative(),
})

export type ProposedDirectiveDiff = z.infer<typeof ProposedDirectiveDiff>
