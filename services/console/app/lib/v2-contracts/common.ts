import { z } from "zod"

/**
 * PROPOSED CONTRACT — no route serves this module yet.
 *
 * Everything under `app/lib/v2-contracts` models what the console needs the
 * backend to serve for the v2 design. The names are prefixed `Proposed` and the
 * schemas are the single source of truth for the fixtures in `v2-fixtures`.
 *
 * A surface may use these only through `useSurfaceData`, which reports them as
 * `fixture` and renders the "Preview · fixtures" / "Proposed contract" chips. A
 * live surface never reads one. When a real route lands, its response schema
 * replaces the proposed one and the fixture registration is removed in the same
 * change.
 */

/** Reserved identifiers for fixtures. Never a real tenant. */
export const ProposedId = z.string().min(1)

export const ProposedTimestamp = z.iso.datetime()

/** Capture policy: what exists to show at all (spec §6). */
export const ProposedContentMode = z.enum(["metadata_only", "full_content"])

export type ProposedContentMode = z.infer<typeof ProposedContentMode>

/** Where a value came from, for the mono provenance label. */
export const ProposedSource = z.object({
  contract: z.string().min(1),
  route: z.string().min(1).nullable(),
})

export type ProposedSource = z.infer<typeof ProposedSource>

/** Page envelope for a proposed read: the rows plus the honesty fields. */
export function proposedPage<Row extends z.ZodType>(row: Row) {
  return z.object({
    rows: z.array(row),
    total: z.number().int().nonnegative(),
    /** True when the read covered a sampled window rather than the population. */
    sampled: z.boolean(),
    window: z.object({
      from: ProposedTimestamp,
      to: ProposedTimestamp,
    }),
    source: ProposedSource,
  })
}
