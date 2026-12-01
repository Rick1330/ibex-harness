import { SURFACES, type SurfaceDefinition, type SurfaceKey } from "~~/shared/operator/surfaces"
import {
  COVERAGE_CONTRACT_ROWS,
  coverageSummary,
  type CoverageContractRow,
  type CoverageContractState,
  type CoverageSummary,
} from "@/lib/coverage-report"

/**
 * Presentation model for Data coverage (board 39).
 *
 * Two outputs:
 *
 * - `coverageRows` — the table's rows, each with the state word, the badge tone
 *   and the "registry" column already resolved. A row is never transformed into
 *   a different claim here; the label is the state.
 * - `coverageParityIssues` — a self-check against `shared/operator/surfaces.ts`.
 *   A live row whose surface is preview, or whose contract the surface does not
 *   name, is an inconsistency rather than a fact, and the page renders the
 *   parity issue instead of the row's claim. This is the "data ends at" marker
 *   for a registry page: the table can only vouch for rows the registry agrees
 *   with.
 */

export type CoverageRowTone = "ok" | "warn" | "neutral"

export type CoverageRow = CoverageContractRow & {
  stateLabel: string
  tone: CoverageRowTone
  registryLabel: string
}

const STATE_LABELS: Record<CoverageContractState, string> = {
  live: "live",
  "not-served": "not served",
  preview: "preview",
}

const STATE_TONES: Record<CoverageContractState, CoverageRowTone> = {
  live: "ok",
  "not-served": "warn",
  preview: "warn",
}

export function coverageRows(rows: readonly CoverageContractRow[] = COVERAGE_CONTRACT_ROWS): CoverageRow[] {
  return rows.map((row) => ({
    ...row,
    stateLabel: STATE_LABELS[row.state],
    tone: STATE_TONES[row.state],
    registryLabel: row.registry,
  }))
}

export type CoverageParityIssue = { contract: string; reason: string }

function surfaceFor(surfaceKey: SurfaceKey): SurfaceDefinition {
  return (SURFACES as Record<SurfaceKey, SurfaceDefinition>)[surfaceKey]
}

function surfaceContractNames(surfaceKey: SurfaceKey): string[] {
  const contract = surfaceFor(surfaceKey).contract
  if (!contract) return []
  return contract.split(" + ").map((entry) => entry.trim())
}

/**
 * Check each row against the surface registry. This is the only place coverage
 * trusts `surfaces.ts`; the route registry is checked in the unit test, which can
 * read the JSON outside the app bundle.
 */
export function coverageParityIssues(
  rows: readonly CoverageContractRow[] = COVERAGE_CONTRACT_ROWS,
): CoverageParityIssue[] {
  const issues: CoverageParityIssue[] = []
  const namedByAnySurface = new Set<string>()
  for (const surface of Object.values(SURFACES) as SurfaceDefinition[]) {
    for (const contract of surface.contract?.split(" + ") ?? []) namedByAnySurface.add(contract.trim())
  }

  for (const row of rows) {
    if (row.state === "live") {
      if (!row.surface) {
        issues.push({ contract: row.contract, reason: "a live row must name the surface that reads it" })
        continue
      }
      const surface = surfaceFor(row.surface)
      if (surface.availability !== "live") {
        issues.push({ contract: row.contract, reason: `${surface.label} is a ${surface.availability} surface` })
      }
      if (!surfaceContractNames(row.surface).includes(row.contract)) {
        issues.push({ contract: row.contract, reason: `${surface.label} does not name this contract` })
      }
    }

    if (row.state === "preview") {
      if (!row.surface) {
        issues.push({ contract: row.contract, reason: "a preview row must name the surface that renders it" })
        continue
      }
      const surface = surfaceFor(row.surface)
      if (surface.availability !== "preview") {
        issues.push({ contract: row.contract, reason: `${surface.label} is a ${surface.availability} surface` })
      }
      if (surface.contract) {
        issues.push({ contract: row.contract, reason: `${surface.label} names a served contract` })
      }
    }

    if (row.state === "not-served" && namedByAnySurface.has(row.contract)) {
      issues.push({ contract: row.contract, reason: "a surface already names this contract" })
    }

    if (row.registry === "design" && row.state === "live") {
      issues.push({ contract: row.contract, reason: "a live row cannot be design-only" })
    }
    if (row.registry === "registry" && row.state !== "live") {
      issues.push({ contract: row.contract, reason: `${row.state} rows are not in the route registry` })
    }
  }

  return issues
}

export type CoverageReport = {
  rows: CoverageRow[]
  summary: CoverageSummary
  issues: CoverageParityIssue[]
  /** True when at least one row contradicts `surfaces.ts`; the page then stops claiming it. */
  degraded: boolean
}

export function buildCoverageReport(rows: readonly CoverageContractRow[] = COVERAGE_CONTRACT_ROWS): CoverageReport {
  if (rows.length === 0) throw new Error("The coverage registry is empty; coverage cannot be reported.")
  const contradictions = coverageParityIssues(rows)
  return {
    rows: coverageRows(rows),
    summary: coverageSummary(rows),
    issues: contradictions,
    degraded: contradictions.length > 0,
  }
}
