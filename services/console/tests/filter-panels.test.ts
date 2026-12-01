import { readdirSync, readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import { FILTER_PANEL_IDS, filterPanelId, type FilterPanelKey } from "../app/lib/filter-panels"

/**
 * The `aria-controls` contract.
 *
 * `aria-controls` is a reference by id. When the id it names is not in the
 * document, axe reports `aria-valid-attr-value` (critical) and a screen reader
 * announces a control that expands nothing. That is exactly what shipped: both
 * list bars hard-coded `session-filters` / `memory-filters`, while the agent tabs
 * render `agent-session-filters` / `agent-memory-filters` — so on
 * `/agents/:id/sessions` and `/agents/:id/memories` the Filters toggle pointed at
 * an id no element carried.
 *
 * The first block checks the reference against the document statically: every
 * *literal* id a template passes to `aria-controls` must be the `id` of some
 * element in `app/`. The second block is the structural half, because a literal
 * can resolve to the wrong page's panel: each list surface must take the id from
 * the registry, and the bar and the panel of one page must be handed the same
 * registry key.
 */

const APP = path.resolve(import.meta.dirname, "../app")

function vueFiles(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...vueFiles(full))
    else if (entry.name.endsWith(".vue")) out.push(full)
  }
  return out
}

const files = vueFiles(APP).map((file) => ({
  file,
  rel: path.relative(APP, file).split(path.sep).join("/"),
  source: readFileSync(file, "utf8"),
}))

/** Every `id="…"` a template renders, plus the registry-backed ids. */
const renderedIds = new Set<string>()
for (const { source } of files) {
  for (const match of source.matchAll(/\sid="([^"]+)"/g)) renderedIds.add(match[1]!)
  for (const match of source.matchAll(/:id="FILTER_PANEL_IDS\.(\w+)"/g)) {
    renderedIds.add(FILTER_PANEL_IDS[match[1] as FilterPanelKey])
  }
}

/** The ids a template passes to `aria-controls`, and the expressions with none. */
const references: Array<{ rel: string; value: string; line: number }> = []
const computedReferences: Array<{ rel: string; expression: string }> = []
for (const { rel, source } of files) {
  for (const match of source.matchAll(/(:?)aria-controls="([^"]*)"/g)) {
    const [, bound, value] = match
    const line = source.slice(0, match.index).split("\n").length
    if (!bound) {
      references.push({ rel, value: value!, line })
      continue
    }
    const literals = [...value!.matchAll(/'([^']+)'|"([^"]+)"/g)].map((entry) => entry[1] ?? entry[2]!)
    if (literals.length === 0) {
      computedReferences.push({ rel, expression: value! })
      continue
    }
    for (const literal of literals) references.push({ rel, value: literal, line })
  }
}

describe("aria-controls resolves to an element", () => {
  it("finds the references it is meant to check", () => {
    // A silent zero-match would make every case below pass for the wrong reason.
    expect(references.length).toBeGreaterThanOrEqual(4)
    expect(renderedIds.size).toBeGreaterThanOrEqual(6)
  })

  it("names an id that some element in app/ renders", () => {
    const dangling = references.filter((reference) => !renderedIds.has(reference.value))
    expect(
      dangling.map((reference) => `${reference.rel}:${reference.line} → aria-controls="${reference.value}"`),
    ).toEqual([])
  })

  it("passes the filter panel id through the prop the panel is handed, never as a literal", () => {
    for (const bar of ["session/list/SessionFilterBar.vue", "memory/list/MemoryFilterBar.vue"]) {
      const source = files.find((entry) => entry.rel === `components/console/${bar}`)!.source
      expect(source, `${bar} must control its panel by prop`).toMatch(
        /:aria-controls="filtersOpen \? panelId : undefined"/,
      )
      expect(source, `${bar} must declare the panelId prop`).toMatch(/\bpanelId: string\b/)
      // No literal panel id in the bar: the page, not the bar, knows which panel it renders.
      expect(source).not.toMatch(/aria-controls="filtersOpen \? '[^']+'/)
    }
  })

  it("keeps only computed expressions where a literal cannot exist", () => {
    // A computed target (a prop, a helper call) is what the pattern is for. What
    // must never appear is a quoted id this file could not resolve — that is the
    // shape the defect had, and it would otherwise slip past the check above.
    for (const reference of computedReferences) {
      expect(
        reference.expression,
        `${reference.rel} passes a literal to aria-controls that no element is checked against`,
      ).not.toMatch(/['"`]/)
      expect(reference.expression, `${reference.rel} passes an empty aria-controls`).toMatch(/[A-Za-z_$]/)
    }
  })
})

describe("filter panel ids", () => {
  const PANELS: Array<{ key: FilterPanelKey; panel: string; label: string }> = [
    { key: "sessions", panel: "session/live/SessionFilterPanel.vue", label: "the Sessions index" },
    { key: "memories", panel: "memory/live/MemoryFilterPanel.vue", label: "the Memories index" },
    { key: "agentSessions", panel: "agent/detail/AgentSessionFilters.vue", label: "an agent's Sessions tab" },
    { key: "agentMemories", panel: "agent/detail/AgentMemoryFilters.vue", label: "an agent's Memories tab" },
  ]

  const PAGES: Array<{ page: string; bar: string; panel: string; key: FilterPanelKey }> = [
    {
      page: "session/live/LiveSessionListView.vue",
      bar: "SessionFilterBar",
      panel: "SessionFilterPanel",
      key: "sessions",
    },
    {
      page: "memory/live/LiveMemoryListView.vue",
      bar: "MemoryFilterBar",
      panel: "MemoryFilterPanel",
      key: "memories",
    },
    {
      page: "agent/detail/AgentSessionsView.vue",
      bar: "SessionFilterBar",
      panel: "AgentSessionFilters",
      key: "agentSessions",
    },
    {
      page: "agent/detail/AgentMemoriesView.vue",
      bar: "MemoryFilterBar",
      panel: "AgentMemoryFilters",
      key: "agentMemories",
    },
  ]

  it("declares one unique, non-empty id per panel", () => {
    const ids = Object.values(FILTER_PANEL_IDS)
    expect(ids.every((id) => id.trim().length > 0)).toBe(true)
    expect(new Set(ids).size).toBe(ids.length)
    for (const key of Object.keys(FILTER_PANEL_IDS) as FilterPanelKey[]) {
      expect(filterPanelId(key)).toBe(FILTER_PANEL_IDS[key])
    }
  })

  it("renders each panel id from the registry, in the panel that owns it", () => {
    for (const entry of PANELS) {
      const file = files.find((candidate) => candidate.rel === `components/console/${entry.panel}`)
      expect(file, `${entry.panel} must exist`).toBeDefined()
      expect(file!.source, `${entry.panel} must render FILTER_PANEL_IDS.${entry.key}`).toContain(
        `:id="FILTER_PANEL_IDS.${entry.key}"`,
      )
      expect(file!.source, `${entry.panel} must import the registry`).toContain("@/lib/filter-panels")
    }
  })

  it("hands a page's bar the same id its panel renders", () => {
    for (const entry of PAGES) {
      const file = files.find((candidate) => candidate.rel === `components/console/${entry.page}`)
      expect(file, `${entry.page} must exist`).toBeDefined()
      const source = file!.source
      expect(source, `${entry.page} must render ${entry.panel}`).toContain(`<${entry.panel}`)
      // The bar's target and the panel's id are one constant, so the two ends of
      // the reference cannot be edited apart.
      expect(source, `${entry.page} must give ${entry.bar} :panel-id="FILTER_PANEL_IDS.${entry.key}"`).toMatch(
        new RegExp(`<${entry.bar}\\s[^>]*:panel-id="FILTER_PANEL_IDS\\.${entry.key}"`),
      )
    }
  })
})
