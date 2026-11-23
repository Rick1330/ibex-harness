import type { SurfaceKey } from "~~/shared/operator/surfaces"

export type FixtureKind = "preview" | "demo"

export type FixtureModule = {
  file: string
  surface: SurfaceKey
  kind: FixtureKind
}

/**
 * Enumerated fixture registry for ADR-0089 §4.
 *
 * Preview fixtures are illustrative rows shown only on `preview` surfaces.
 * The demo module is the compile-time `import.meta.dev` substitution for
 * live-shaped reads; it is not a data mode and never activates in a
 * production build.
 */
export const FIXTURE_MODULES: FixtureModule[] = [
  { file: "access-preview.ts", surface: "access", kind: "preview" },
  { file: "analytics-preview.ts", surface: "analytics", kind: "preview" },
  { file: "audit-preview.ts", surface: "audit", kind: "preview" },
  { file: "budget-preview.ts", surface: "budgets", kind: "preview" },
  { file: "console-demo.ts", surface: "overview", kind: "demo" },
  { file: "drift-preview.ts", surface: "drift", kind: "preview" },
  { file: "incident-preview.ts", surface: "incidents", kind: "preview" },
  { file: "policy-preview.ts", surface: "policies", kind: "preview" },
  { file: "provider-preview.ts", surface: "providers", kind: "preview" },
  { file: "settings-preview.ts", surface: "settings", kind: "preview" },
  { file: "tool-preview.ts", surface: "mcp-tools", kind: "preview" },
]

export const PREVIEW_FIXTURE_FILES: string[] = FIXTURE_MODULES.filter((module) => module.kind === "preview").map(
  (module) => module.file,
)

export const DEMO_FIXTURE_FILES: string[] = FIXTURE_MODULES.filter((module) => module.kind === "demo").map(
  (module) => module.file,
)

/**
 * The v2 proposed-contract fixture layer (`app/lib/v2-fixtures`).
 *
 * These fixtures are shared across surfaces rather than owned by one preview
 * surface, and they are typed against `app/lib/v2-contracts` instead of a served
 * contract. They are enumerated here so the fixture set stays closed and
 * reviewable, but they are deliberately not `PREVIEW_FIXTURE_FILES`: a surface key
 * would be a false claim about which surface reads them. Only `useSurfaceData`
 * hands one to a view, and only for a preview surface.
 */
export const V2_FIXTURE_FILES: string[] = [
  "audit.ts",
  "chrome.ts",
  "conversation.ts",
  "directive.ts",
  "index.ts",
  "memory.ts",
  "timeseries.ts",
  "trace.ts",
]

/** Fixture module -> the proposed contract module it conforms to. */
export const V2_FIXTURE_CONTRACTS: Record<string, string> = {
  "audit.ts": "v2-contracts/audit",
  "chrome.ts": "v2-contracts/chrome",
  "conversation.ts": "v2-contracts/conversation",
  "directive.ts": "v2-contracts/directive",
  "memory.ts": "v2-contracts/memory",
  "timeseries.ts": "v2-contracts/timeseries",
  "trace.ts": "v2-contracts/trace",
}

