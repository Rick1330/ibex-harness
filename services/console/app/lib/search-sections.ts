import { createPredicate } from "@/lib/query"
import type { PaletteQuery } from "@/lib/search-query"
import { rankRows } from "@/lib/search-rank"
import {
  isScopeVisible,
  PALETTE_SCOPE_ORDER,
  paletteScope,
  SEARCH_ALIASES,
  SEARCH_FIELDS,
  SEARCH_TEXT_FIELDS,
  type PaletteRow,
  type PaletteScope,
  type PaletteScopeFilter,
  type PaletteScopeId,
} from "@/lib/search-model"

/**
 * Assemble the palette's rendered sections from the rows that were read.
 *
 * Sections, in render order:
 *
 * - `recent`      rows opened from the palette in this tab, only when nothing
 *                 has been typed and `All` is selected;
 * - `scope`       rows from a live scope, ranked by `search-rank.ts` and grouped
 *                 in the board's order. A scope with no rows renders only when
 *                 the operator filtered to it, where an empty list is the
 *                 honest answer;
 * - `error`       the Agents read failed. It renders in the Agents position so
 *                 a failed search never reads as "nothing matched";
 * - `pending`     the Agents read is in flight;
 * - `unavailable` one block, last, naming the contract each remaining scope
 *                 would need. The palette never filters a first page locally and
 *                 calls the result a search hit.
 */

export type AgentReadState = {
  rows: PaletteRow[]
  pending: boolean
  /** `contract · status · request id` when the read failed, else `null`. */
  failureMeta: string | null
}

export type PaletteSection =
  | { kind: "recent"; key: "recent"; label: string; rows: PaletteRow[] }
  | { kind: "scope"; key: PaletteScopeId; label: string; rows: PaletteRow[] }
  | { kind: "error"; key: "agents"; label: string; meta: string }
  | { kind: "pending"; key: "agents"; label: string }
  | { kind: "unavailable"; key: "unavailable"; label: string; scopes: PaletteScope[] }

export type SectionInput = {
  query: PaletteQuery
  filter: PaletteScopeFilter
  recents: PaletteRow[]
  pages: PaletteRow[]
  agents: AgentReadState
}

export type PaletteSections = {
  sections: PaletteSection[]
  /** Rows in render order: the list `↑`/`↓` walks and `Enter` opens. */
  navigable: PaletteRow[]
  /** Count announced in the live region. */
  count: number
  /** True while the one live entity scope is still being read. */
  pending: boolean
}

const FIELDS: Record<string, "text"> = { ...SEARCH_FIELDS }

function pagePredicate(query: PaletteQuery) {
  return createPredicate<PaletteRow>(query.state, {
    fields: FIELDS,
    textFields: SEARCH_TEXT_FIELDS,
    aliases: SEARCH_ALIASES,
  })
}

/**
 * Agents are filtered by the structured clauses only: the free text was applied
 * by `operator.agents.read.v1` itself, which also matches fields this palette
 * does not carry (slug, description). Re-testing those terms against the label
 * would hide a row the API legitimately returned.
 */
function agentPredicate(query: PaletteQuery) {
  return createPredicate<PaletteRow>(query.structured, {
    fields: FIELDS,
    textFields: SEARCH_TEXT_FIELDS,
    aliases: SEARCH_ALIASES,
  })
}

export function buildPaletteSections(input: SectionInput): PaletteSections {
  const { query, filter, recents, pages, agents } = input
  const idle = query.state.clauses.length === 0
  const terms = query.terms

  const sections: PaletteSection[] = []
  const navigable: PaletteRow[] = []

  const recentRows = filter === "all" && idle ? recents.slice(0, 5) : []
  if (recentRows.length > 0) {
    sections.push({ kind: "recent", key: "recent", label: "Recent", rows: recentRows })
    navigable.push(...recentRows)
  }

  const visiblePages = idle
    ? pages.filter((row) => !recentRows.some((recent) => recent.id === row.id))
    : pages.filter(pagePredicate(query))

  const rowsByScope: Record<PaletteScopeId, PaletteRow[]> = {
    pages: rankRows(visiblePages, terms),
    agents: rankRows(agents.rows.filter(agentPredicate(query)), terms),
    sessions: [],
    memories: [],
    runs: [],
    directives: [],
    tools: [],
  }

  const unavailable: PaletteScope[] = []

  for (const scope of PALETTE_SCOPE_ORDER) {
    if (!isScopeVisible(filter, scope)) continue
    const meta = paletteScope(scope)
    if (meta.availability !== "live") {
      unavailable.push(meta)
      continue
    }

    if (scope === "agents" && agents.failureMeta) {
      sections.push({ kind: "error", key: "agents", label: meta.group, meta: agents.failureMeta })
      continue
    }
    if (scope === "agents" && agents.pending) {
      sections.push({ kind: "pending", key: "agents", label: meta.group })
      continue
    }

    const rows = rowsByScope[scope]
    if (rows.length === 0 && filter !== scope) continue
    sections.push({ kind: "scope", key: scope, label: meta.group, rows })
    navigable.push(...rows)
  }

  // One block, last: with `All` selected the operator still learns which scopes
  // cannot answer, without five dashed headings breaking up the results. At rest
  // it stays out of the way; the footer names the same scopes. `isScopeVisible`
  // above already narrows the list to the selected scope, so choosing `Memories`
  // reports Memories alone.
  if (unavailable.length > 0 && (!idle || filter !== "all")) {
    sections.push({ kind: "unavailable", key: "unavailable", label: "Not available", scopes: unavailable })
  }

  return { sections, navigable, count: navigable.length, pending: agents.pending }
}
