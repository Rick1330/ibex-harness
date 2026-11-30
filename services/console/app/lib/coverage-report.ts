import { SURFACES, SURFACE_LIST, type SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * Data coverage (board 39): what this console can and cannot show, by contract.
 *
 * This page is a truth page, so nothing here is sampled, illustrated, or
 * invented. Each row names a contract, whether this build serves it, the pages
 * that read it, and whether the id is registered in the route registry or is
 * still design-only. The table below is the single place a coverage claim is
 * written down; `tests/coverage-report.test.ts` checks it against
 * `shared/operator/surfaces.ts` and the route registry, so a row cannot drift
 * away from the surface it describes.
 *
 * `/coverage` renders on the existing `platform` surface definition (plan D5):
 * it adds no surface and promotes none.
 */

/** The surface `/coverage` renders under. Not a new registry entry. */
export const COVERAGE_SURFACE_KEY: SurfaceKey = "platform"

export const COVERAGE_SOURCES = [
  "shared/operator/surfaces.ts",
  "engineering/architecture-v2/contracts/rest-route-registry.json",
] as const

export type CoverageContractState = "live" | "not-served" | "preview"
export type CoverageRegistryKind = "registry" | "design"

export type CoverageContractRow = {
  contract: string
  state: CoverageContractState
  /** The board's "Used by" label, kept verbatim. */
  usedBy: string
  registry: CoverageRegistryKind
  /** The surface this row's availability is checked against. Absent for design-only gaps. */
  surface?: SurfaceKey
}

export const COVERAGE_STATE_LABELS: Record<CoverageContractState, string> = {
  live: "live",
  "not-served": "not served",
  preview: "preview",
}

export const COVERAGE_STATE_MEANING: Record<CoverageContractState, string> = {
  live: "A route serves this contract and a console surface reads it.",
  "not-served": "No route serves this contract. The page that would use it renders IxNotExposed, never a fixture.",
  preview: "No route serves this contract. The surface renders labelled fixtures behind the seam.",
}

export const COVERAGE_CONTRACT_ROWS: readonly CoverageContractRow[] = [
  { contract: "operator.overview.read.v1", state: "live", usedBy: "Overview", registry: "registry", surface: "overview" },
  { contract: "operator.agents.read.v1", state: "live", usedBy: "Agents, Agent detail", registry: "registry", surface: "agents" },
  { contract: "operator.sessions.read.v1", state: "live", usedBy: "Sessions, Session detail", registry: "registry", surface: "sessions" },
  {
    contract: "operator.memories.read.v1",
    state: "live",
    usedBy: "Memories, Memory detail (metadata, lineage)",
    registry: "registry",
    surface: "memories",
  },
  {
    contract: "operator.traces.read.v1",
    state: "live",
    usedBy: "Explore, Run detail (assembly, candidates)",
    registry: "registry",
    surface: "explore",
  },
  { contract: "operator.evidence.summary.v1", state: "live", usedBy: "Evidence", registry: "registry", surface: "evidence" },
  {
    contract: "operator.directives.read.v1",
    state: "live",
    usedBy: "Directives (versions, pointer)",
    registry: "registry",
    surface: "directives",
  },
  {
    contract: "operator.platform.health.v1",
    state: "live",
    usedBy: "Platform, Overview",
    registry: "registry",
    surface: "platform",
  },
  {
    contract: "operator.timeseries.read",
    state: "not-served",
    usedBy: "Charts in this design use sampled series until it exists",
    registry: "design",
  },
  { contract: "operator.sessions.messages", state: "not-served", usedBy: "Message content", registry: "design" },
  { contract: "operator.memories.content", state: "not-served", usedBy: "Memory text", registry: "design" },
  {
    contract: "operator.directives.content",
    state: "not-served",
    usedBy: "Directive text and version diff",
    registry: "design",
  },
  {
    contract: "operator.traces.payload",
    state: "not-served",
    usedBy: "Prompt and completion payloads",
    registry: "design",
  },
  { contract: "operator.evidence.redaction", state: "not-served", usedBy: "Field-level redaction", registry: "design" },
  { contract: "operator.platform.capacity", state: "not-served", usedBy: "Capacity and cost", registry: "design" },
  {
    contract: "operator.policies.read",
    state: "preview",
    usedBy: "Policies (fixture, org_demo_)",
    registry: "design",
    surface: "policies",
  },
  {
    contract: "operator.settings.read",
    state: "preview",
    usedBy: "Settings (fixture, org_demo_)",
    registry: "design",
    surface: "settings",
  },
] as const

export type CoverageSummary = {
  live: number
  notServed: number
  preview: number
  total: number
  /** Whole-percent share of rows that are served, rounded like the board's "47%". */
  livePercent: number
  fullyLiveSurfaces: number
  totalSurfaces: number
}

export function coverageSummary(rows: readonly CoverageContractRow[] = COVERAGE_CONTRACT_ROWS): CoverageSummary {
  const live = rows.filter((row) => row.state === "live").length
  const notServed = rows.filter((row) => row.state === "not-served").length
  const preview = rows.filter((row) => row.state === "preview").length
  const total = rows.length
  return {
    live,
    notServed,
    preview,
    total,
    livePercent: total === 0 ? 0 : Math.round((live / total) * 100),
    fullyLiveSurfaces: SURFACE_LIST.filter((surface) => surface.availability === "live").length,
    totalSurfaces: SURFACE_LIST.length,
  }
}

export type CoverageFilter = "all" | CoverageContractState

export const COVERAGE_FILTERS: { value: CoverageFilter; label: string }[] = [
  { value: "all", label: "All contracts" },
  { value: "live", label: "Live" },
  { value: "not-served", label: "Not served" },
  { value: "preview", label: "Preview" },
]

export function isCoverageFilter(value: unknown): value is CoverageFilter {
  return value === "all" || value === "live" || value === "not-served" || value === "preview"
}

/** Filter for the table's state and text controls. Pure, so the URL and the view share one rule. */
export function filterCoverageRows(
  rows: readonly CoverageContractRow[],
  filter: CoverageFilter,
  search: string,
): CoverageContractRow[] {
  const needle = search.trim().toLowerCase()
  return rows.filter((row) => {
    if (filter !== "all" && row.state !== filter) return false
    if (!needle) return true
    return `${row.contract} ${row.usedBy} ${row.registry}`.toLowerCase().includes(needle)
  })
}

/** The board's counts sentence above the table. */
export function coverageCountLabel(summary: CoverageSummary): string {
  return `${summary.live} live · ${summary.notServed} not served · ${summary.preview} preview`
}

export const COVERAGE_MEANING =
  "Coverage is a property of the console's contracts, not of an organization's data. A live row means a route serves the contract and a page reads it; a not-served row means the page that needs it renders an explicit gap; a preview row means the surface renders labelled fixtures until its contract exists."

export const COVERAGE_WHY_ONE_PAGE = {
  title: "Why one page",
  body: "Every page used to carry its own dashed panels for missing data. They filled the screen with absence. Coverage now lives here, and a page shows only a small inline marker where something is missing.",
}

export const COVERAGE_HOW_A_GAP_CLOSES = [
  { label: "1. Contract registered", value: "registry" },
  { label: "2. Reads replace fixture", value: "live" },
  { label: "3. Page marker disappears", value: "here updates" },
]

export const COVERAGE_GAPS = [
  {
    label: "Charts",
    reason: "this design uses sampled series; a timeseries contract is the biggest single unlock",
    source: "operator.timeseries.read",
  },
]

/**
 * The surface definition `/coverage` renders on, resolved by key so the page
 * cannot quietly claim a surface of its own.
 */
export function coverageSurface() {
  return SURFACES[COVERAGE_SURFACE_KEY]
}
