import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import { SURFACES, type SurfaceDefinition } from "../shared/operator/surfaces"
import {
  COVERAGE_CONTRACT_ROWS,
  COVERAGE_SOURCES,
  COVERAGE_SURFACE_KEY,
  coverageCountLabel,
  coverageSummary,
  coverageSurface,
  filterCoverageRows,
  type CoverageContractRow,
} from "../app/lib/coverage-report"
import { buildCoverageReport, coverageParityIssues } from "../app/lib/coverage-view"

const registryPath = path.resolve(
  import.meta.dirname,
  "../../../engineering/architecture-v2/contracts/rest-route-registry.json",
)
const registry = JSON.parse(readFileSync(registryPath, "utf8")) as {
  routes: Array<{ contract_id: string }>
  grpc_methods: Array<{ contract_id: string }>
  mcp_tools: Array<{ contract_id: string }>
}
const registered = new Set(
  [...registry.routes, ...registry.grpc_methods, ...registry.mcp_tools].map((row) => row.contract_id),
)

describe("coverage registry", () => {
  it("carries the board's seventeen rows and its counts", () => {
    expect(COVERAGE_CONTRACT_ROWS).toHaveLength(17)
    const summary = coverageSummary()
    expect(summary.live).toBe(8)
    expect(summary.notServed).toBe(7)
    expect(summary.preview).toBe(2)
    expect(summary.livePercent).toBe(47)
    expect(coverageCountLabel(summary)).toBe("8 live · 7 not served · 2 preview")
  })

  it("keeps the board's column labels and a reason for every row", () => {
    for (const row of COVERAGE_CONTRACT_ROWS) {
      expect(row.contract.length, row.usedBy).toBeGreaterThan(0)
      expect(row.usedBy.length, row.contract).toBeGreaterThan(0)
      expect(["live", "not-served", "preview"]).toContain(row.state)
      expect(["registry", "design"]).toContain(row.registry)
    }
  })

  it("splits live ids from design ids exactly as the route registry does", () => {
    for (const row of COVERAGE_CONTRACT_ROWS) {
      if (row.state === "live") {
        expect(registered.has(row.contract), `${row.contract} is called live but is not in the registry`).toBe(true)
      } else {
        expect(registered.has(row.contract), `${row.contract} is design-only but the registry serves it`).toBe(false)
      }
    }
  })

  it("agrees with shared/operator/surfaces.ts on every surface it names", () => {
    expect(coverageParityIssues()).toEqual([])
  })

  it("renders on the existing platform surface and adds none", () => {
    const surface = coverageSurface() as SurfaceDefinition
    expect(COVERAGE_SURFACE_KEY).toBe("platform")
    expect(surface.path).toBe("/platform")
    expect(surface.availability).toBe("live")
    expect(Object.values(SURFACES).some((entry) => entry.path === "/coverage")).toBe(false)
  })

  it("names both registry files it reads", () => {
    expect(COVERAGE_SOURCES).toEqual([
      "shared/operator/surfaces.ts",
      "engineering/architecture-v2/contracts/rest-route-registry.json",
    ])
  })
})

describe("coverage report", () => {
  it("builds without a contradiction and is not degraded", () => {
    const report = buildCoverageReport()
    expect(report.degraded).toBe(false)
    expect(report.issues).toEqual([])
    expect(report.rows).toHaveLength(17)
    expect(report.rows.every((row) => row.stateLabel.length > 0)).toBe(true)
  })

  it("fails closed instead of claiming coverage for an empty registry", () => {
    expect(() => buildCoverageReport([])).toThrow(/coverage registry is empty/i)
  })

  it("reports a row that contradicts the surface registry as an issue, not a fact", () => {
    const broken: CoverageContractRow[] = [
      {
        contract: "operator.settings.read",
        state: "live",
        usedBy: "Settings",
        registry: "registry",
        surface: "settings",
      },
    ]
    expect(coverageParityIssues(broken)).not.toEqual([])
    expect(buildCoverageReport(broken).degraded).toBe(true)
  })

  it("filters by state and text without changing a row's claim", () => {
    const live = filterCoverageRows(COVERAGE_CONTRACT_ROWS, "live", "")
    expect(live).toHaveLength(8)
    const messages = filterCoverageRows(COVERAGE_CONTRACT_ROWS, "all", "message content")
    expect(messages.map((row) => row.contract)).toEqual(["operator.sessions.messages"])
    expect(filterCoverageRows(COVERAGE_CONTRACT_ROWS, "preview", "settings").map((row) => row.contract)).toEqual([
      "operator.settings.read",
    ])
  })
})
