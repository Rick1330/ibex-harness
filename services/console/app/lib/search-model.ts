import type { Component } from "vue"
import { SURFACES, type SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The ⌘K palette (board 06) as data: which scopes exist, the order they are
 * grouped in, and whether each scope has a served text query.
 *
 * Pure: no DOM, no Vue runtime, no data access. `search-sections.ts` assembles
 * the rendered sections from these rows, `search-rank.ts` orders them and
 * `search-query.ts` reads the query language.
 *
 * Honesty rule. A scope is `live` only when the contract behind it accepts a
 * text query. The rest are `unavailable` and name the contract a text query
 * would need, so the palette says "not available" instead of showing rows it
 * filtered locally from a first page and passing them off as search hits.
 */

/** The board's own scope names, in the board's order. */
export type PaletteScopeId =
  | "sessions"
  | "memories"
  | "agents"
  | "runs"
  | "pages"
  | "directives"
  | "tools"

/** `all` is the board's default chip; every other value narrows to one scope. */
export type PaletteScopeFilter = "all" | PaletteScopeId

export type PaletteAvailability = "live" | "unavailable"

export type PaletteScope = {
  id: PaletteScopeId
  /** Chip label (board 06). */
  chip: string
  /** Group header above the rows (board 06 renders it upper-case). */
  group: string
  availability: PaletteAvailability
  /**
   * Where the rows come from, or the contract a text query would need. Always
   * a name that exists in the repository: a registry contract or the module
   * that owns the data.
   */
  source: string
  /** Why the scope cannot be searched, phrased for a reader. `null` when live. */
  reason: string | null
}

/**
 * One navigable result. The shape is deliberately flat and queryable with
 * `createPredicate`: every field here is either declared in `SEARCH_FIELDS` or
 * searched as free text, so a `field:value` clause narrows rows instead of
 * being silently ignored.
 */
export type PaletteRow = {
  /** Stable across renders: `pages:sessions`, `agents:<uuid>`. */
  id: string
  scope: PaletteScopeId
  label: string
  /** The mono secondary line (board 06): group for a page, provider · model for an agent. */
  detail: string
  /** Path to open. Internal absolute path; never an absolute URL. */
  to: string
  icon: Component
  /** ISO timestamp used only to break a ranking tie. `null` never outranks a date. */
  recency: string | null
  /**
   * The identifier free text may match: the page key or the entity id. Kept
   * apart from `id`, because an internal key such as `pages:sessions` would make
   * every page match the letter `s`.
   */
  reference: string
  /** Query vocabulary carried by the row, when the contract exposes it. */
  status: string | null
  provider: string | null
  model: string | null
  tags: string[]
  /** The navigation group for a page row; `null` for an entity row. */
  group: string | null
}

/**
 * The registry contract that serves a surface's list read, or `null` when the
 * surface is design-only. Taking the first half of `SURFACES[key].contract`
 * keeps the name aligned with `rest-route-registry.json` through
 * `surfaces.test.ts` instead of restating it here.
 */
function listContract(key: SurfaceKey): string | null {
  const surface = SURFACES[key]
  if (surface.contractStatus === "design" || !("contract" in surface) || !surface.contract) return null
  return surface.contract.split(" + ")[0] ?? null
}

function contractSource(key: SurfaceKey): string {
  return listContract(key) ?? "design-only surface · no served contract"
}

const NO_TEXT_QUERY = "no text query in this contract"

/**
 * Board 06 order, kept literal: Sessions, Memories, Agents, Runs, Go to. The two
 * scopes the board lists in the brief but does not draw (Directives, Tools)
 * follow, so the palette covers the board's scope set without reordering the
 * groups the board does show.
 */
export const PALETTE_SCOPE_ORDER: PaletteScopeId[] = [
  "sessions",
  "memories",
  "agents",
  "runs",
  "pages",
  "directives",
  "tools",
]

const SCOPES: PaletteScope[] = [
  {
    id: "sessions",
    chip: "Sessions",
    group: "Sessions",
    availability: "unavailable",
    source: contractSource("sessions"),
    reason: NO_TEXT_QUERY,
  },
  {
    id: "memories",
    chip: "Memories",
    group: "Memories",
    availability: "unavailable",
    source: contractSource("memories"),
    reason: NO_TEXT_QUERY,
  },
  {
    id: "agents",
    chip: "Agents",
    group: "Agents",
    availability: "live",
    source: contractSource("agents"),
    reason: null,
  },
  {
    id: "runs",
    chip: "Runs",
    group: "Runs",
    availability: "unavailable",
    source: contractSource("explore"),
    reason: "identifier filters only, no text query",
  },
  {
    id: "pages",
    chip: "Go to",
    group: "Go to",
    availability: "live",
    source: "app/lib/navigation.ts",
    reason: null,
  },
  {
    id: "directives",
    chip: "Directives",
    group: "Directives",
    availability: "unavailable",
    source: contractSource("directives"),
    reason: NO_TEXT_QUERY,
  },
  {
    id: "tools",
    chip: "Tools",
    group: "Tools",
    availability: "unavailable",
    source: contractSource("mcp-tools"),
    reason: "no served operator tool inventory",
  },
]

export const PALETTE_SCOPES: Record<PaletteScopeId, PaletteScope> = Object.fromEntries(
  SCOPES.map((scope) => [scope.id, scope]),
) as Record<PaletteScopeId, PaletteScope>

/** Chips in render order: the board's `All` first, then the scopes. */
export const PALETTE_SCOPE_FILTERS: Array<{ id: PaletteScopeFilter; chip: string }> = [
  { id: "all", chip: "All" },
  ...PALETTE_SCOPE_ORDER.map((id) => ({ id, chip: PALETTE_SCOPES[id].chip })),
]

export function paletteScope(id: PaletteScopeId): PaletteScope {
  return PALETTE_SCOPES[id]
}

/** Lower is earlier. Used for grouping and for a stable final tie-break. */
export function scopeOrder(id: PaletteScopeId): number {
  return PALETTE_SCOPE_ORDER.indexOf(id)
}

export function isScopeVisible(filter: PaletteScopeFilter, id: PaletteScopeId): boolean {
  return filter === "all" || filter === id
}

/** The empty state's next step: scopes that need a contract before they can search. */
export function unavailableScopes(): PaletteScope[] {
  return PALETTE_SCOPE_ORDER.map(paletteScope).filter((scope) => scope.availability === "unavailable")
}

/**
 * The fields a palette row answers to. Declared here rather than derived, so the
 * vocabulary and the predicate cannot drift apart: a field the palette suggests
 * is a field the rows declare, and a field it does not declare never matches.
 *
 * `group`, `sort`, `view`, `range`, `from` and `to` are reserved keys in the
 * query language (`parse.ts`), so they are deliberately absent: suggesting a
 * field whose clause the parser consumes as presentation state would promise a
 * filter that does not filter.
 */
export const SEARCH_FIELDS = {
  scope: "text",
  status: "text",
  provider: "text",
  model: "text",
  tag: "text",
  agent: "text",
} as const

/** Keys free text is matched against, in order. */
export const SEARCH_TEXT_FIELDS = ["label", "detail", "reference"]

/** Query field name → row property, when they differ. */
export const SEARCH_ALIASES: Record<string, string> = {
  // `agent:support-concierge` names the agent a row is about; for an agent row
  // that is its own label, so the alias keeps one spelling across scopes.
  agent: "label",
  tag: "tags",
}
