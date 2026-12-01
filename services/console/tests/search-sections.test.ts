import { describe, expect, it } from "vitest"
import { Bot, Compass } from "@lucide/vue"

import { SURFACES } from "~~/shared/operator/surfaces"
import type { OperatorAgent } from "~~/shared/operator/contracts"
import type { PaletteRow } from "../app/lib/search-model"
import {
  isScopeVisible,
  PALETTE_SCOPE_FILTERS,
  PALETTE_SCOPE_ORDER,
  PALETTE_SCOPES,
  paletteScope,
  scopeOrder,
  SEARCH_FIELDS,
  unavailableScopes,
} from "../app/lib/search-model"
import { readPaletteQuery } from "../app/lib/search-query"
import { buildPaletteSections, type AgentReadState } from "../app/lib/search-sections"
import {
  agentDetail,
  agentRecency,
  agentRows,
  fieldValues,
  pageRows,
  RECENT_LIMIT,
  rememberRecent,
  suggestionValues,
} from "../app/lib/search-rows"

function row(overrides: Partial<PaletteRow> & { label: string }): PaletteRow {
  return {
    id: `pages:${overrides.label.toLowerCase()}`,
    scope: "pages",
    detail: "Lifecycle · page",
    to: "/",
    icon: Compass,
    recency: null,
    reference: overrides.label.toLowerCase(),
    status: null,
    provider: null,
    model: null,
    tags: [],
    group: "Lifecycle",
    ...overrides,
  }
}

const agent: OperatorAgent = {
  id: "11111111-2222-4333-8444-555555555555",
  slug: "support-concierge",
  name: "Support Concierge",
  description: "Handles refunds",
  status: "active",
  default_provider: "openai",
  default_model: "gpt-4.1-mini",
  tags: ["billing"],
  total_sessions: 12,
  total_memories: 4,
  total_tokens_used: 900,
  last_active_at: "2026-11-29T11:46:00Z",
  created_at: "2026-11-01T00:00:00Z",
  updated_at: "2026-11-29T12:00:00Z",
}

const idleAgents: AgentReadState = { rows: [], pending: false, failureMeta: null }

describe("scope table", () => {
  it("keeps the board's scope order and chip names", () => {
    expect(PALETTE_SCOPE_ORDER).toEqual([
      "sessions",
      "memories",
      "agents",
      "runs",
      "pages",
      "directives",
      "tools",
    ])
    expect(PALETTE_SCOPE_FILTERS.map((chip) => chip.chip)).toEqual([
      "All",
      "Sessions",
      "Memories",
      "Agents",
      "Runs",
      "Go to",
      "Directives",
      "Tools",
    ])
  })

  it("marks only pages and agents as searchable", () => {
    for (const scope of PALETTE_SCOPE_ORDER) {
      expect(paletteScope(scope).availability === "live").toBe(scope === "pages" || scope === "agents")
    }
  })

  it("names a contract that exists in the surface registry, or says there is none", () => {
    const served = [
      ["sessions", SURFACES.sessions.contract],
      ["memories", SURFACES.memories.contract],
      ["agents", SURFACES.agents.contract],
      ["runs", SURFACES.explore.contract],
      ["directives", SURFACES.directives.contract],
    ] as const
    for (const [scope, contract] of served) {
      const first = contract.split(" + ")[0]
      expect(paletteScope(scope).source).toBe(first)
    }
    expect(paletteScope("tools").source).toContain("no served contract")
    expect(paletteScope("pages").source).toBe("app/lib/navigation.ts")
  })

  it("gives every unavailable scope a reason and every live scope none", () => {
    for (const scope of PALETTE_SCOPE_ORDER) {
      const meta = PALETTE_SCOPES[scope]
      if (meta.availability === "unavailable") expect(meta.reason).toBeTruthy()
      else expect(meta.reason).toBeNull()
    }
    expect(unavailableScopes().map((scope) => scope.id)).toEqual([
      "sessions",
      "memories",
      "runs",
      "directives",
      "tools",
    ])
  })

  it("orders scopes by the board and filters visibility", () => {
    expect(scopeOrder("sessions")).toBeLessThan(scopeOrder("memories"))
    expect(scopeOrder("pages")).toBeLessThan(scopeOrder("directives"))
    expect(isScopeVisible("all", "tools")).toBe(true)
    expect(isScopeVisible("agents", "agents")).toBe(true)
    expect(isScopeVisible("agents", "pages")).toBe(false)
  })

  it("declares exactly the fields the rows carry", () => {
    expect(Object.keys(SEARCH_FIELDS).sort()).toEqual(
      ["agent", "model", "provider", "scope", "status", "tag"].sort(),
    )
  })
})

describe("pageRows", () => {
  it("lists the core lifecycle pages in navigation order", () => {
    expect(pageRows().map((entry) => entry.label)).toEqual([
      "Overview",
      "Agents",
      "Sessions",
      "Memories",
      "Evidence",
      "Directives",
      "Policies",
      "Explore",
      "Platform",
      "Settings",
    ])
  })

  it("does not include the platform-tier previews", () => {
    expect(pageRows().some((entry) => entry.label === "Incidents")).toBe(false)
  })

  it("carries a stable id, a mono detail and the page's own icon", () => {
    const sessions = pageRows().find((entry) => entry.label === "Sessions")
    expect(sessions).toMatchObject({ id: "pages:sessions", detail: "Lifecycle · page", to: "/sessions" })
    expect(sessions?.icon).toBeDefined()
  })
})

describe("agentRows", () => {
  it("reads the board's secondary line from the contract", () => {
    expect(agentDetail(agent)).toBe("openai · gpt-4.1-mini")
    expect(agentRows({ data: [agent], pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 } })[0]).toMatchObject({
      id: `agents:${agent.id}`,
      label: "Support Concierge",
      detail: "openai · gpt-4.1-mini",
      to: `/agents/${agent.id}`,
      status: "active",
      provider: "openai",
      model: "gpt-4.1-mini",
      tags: ["billing"],
    })
  })

  it("says a field is not recorded instead of guessing it", () => {
    expect(agentDetail({ ...agent, default_provider: null, default_model: null })).toBe(
      "not recorded (provider) · not recorded (model)",
    )
  })

  it("ranks by last activity, falling back to the record update", () => {
    expect(agentRecency(agent)).toBe("2026-11-29T11:46:00Z")
    expect(agentRecency({ ...agent, last_active_at: null })).toBe("2026-11-29T12:00:00Z")
  })

  it("returns no rows for a read that has not resolved", () => {
    expect(agentRows(null)).toEqual([])
  })

  it("uses the agent icon for agent rows", () => {
    const rows = agentRows({ data: [agent], pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 } })
    expect(rows[0]?.icon).toBe(Bot)
  })
})

describe("suggestion values and recents", () => {
  it("derives values from the loaded rows only", () => {
    const rows = [row({ label: "Agents", status: "active" }), row({ label: "Sessions" })]
    expect(fieldValues(rows, "status")).toEqual(["active"])
    expect(suggestionValues(rows).status).toEqual(["active"])
    expect(suggestionValues(rows).tag).toEqual([])
  })

  it("offers agent names for `agent:`, never page labels", () => {
    const page = row({ label: "Sessions" })
    const loaded = agentRows({
      data: [agent],
      pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
    })
    expect(suggestionValues([page, ...loaded]).agent).toEqual(["Support Concierge"])
    expect(suggestionValues([page]).agent).toEqual([])
  })

  it("remembers the newest rows once, capped", () => {
    let recents: PaletteRow[] = []
    for (let index = 0; index < RECENT_LIMIT + 2; index += 1) {
      recents = rememberRecent(recents, row({ label: `Page ${index}`, id: `pages:${index}` }))
    }
    expect(recents).toHaveLength(RECENT_LIMIT)
    expect(recents[0]?.id).toBe(`pages:${RECENT_LIMIT + 1}`)

    const again = rememberRecent(recents, row({ label: "Page 6", id: "pages:6" }))
    expect(again).toHaveLength(RECENT_LIMIT)
    expect(again[0]?.id).toBe("pages:6")
    expect(again.filter((entry) => entry.id === "pages:6")).toHaveLength(1)
  })
})

describe("buildPaletteSections", () => {
  const pages = [
    row({ label: "Sessions", id: "pages:sessions", to: "/sessions" }),
    row({ label: "Memories", id: "pages:memories", to: "/memories" }),
    row({ label: "Agents", id: "pages:agents", to: "/agents" }),
  ]
  const agentRow = agentRows({
    data: [agent],
    pagination: { has_more: false, next_cursor: null, prev_cursor: null, total_count: 1 },
  })[0]!

  function build(raw: string, filter: Parameters<typeof buildPaletteSections>[0]["filter"] = "all", agents = idleAgents, recents: PaletteRow[] = []) {
    return buildPaletteSections({ query: readPaletteQuery(raw), filter, recents, pages, agents })
  }

  it("shows recent rows and the page list at rest, and nothing else", () => {
    const result = build("", "all", idleAgents, [pages[0]!])
    expect(result.sections.map((section) => section.key)).toEqual(["recent", "pages"])
    expect(result.navigable.map((entry) => entry.id)).toEqual(["pages:sessions", "pages:memories", "pages:agents"])
    expect(result.count).toBe(3)
  })

  it("keeps the board's group order when a query matches everything", () => {
    const result = build("s", "all", { rows: [agentRow], pending: false, failureMeta: null })
    expect(result.sections.map((section) => section.key)).toEqual(["agents", "pages", "unavailable"])
  })

  it("does not show a scope with no matches under All", () => {
    const result = build("sessions")
    expect(result.sections.map((section) => section.key)).toEqual(["pages", "unavailable"])
    expect(result.sections.filter((section) => section.kind === "scope").map((section) => section.key)).toEqual([
      "pages",
    ])
  })

  it("shows an empty line when the operator filtered to a scope with no matches", () => {
    const result = build("zzz", "pages")
    expect(result.sections).toHaveLength(1)
    expect(result.sections[0]).toMatchObject({ kind: "scope", key: "pages", rows: [] })
    expect(result.count).toBe(0)
  })

  it("does not match every page through its internal key", () => {
    // `pages:overview` contains an `s`; free text must not read the row's key,
    // or a one-letter query would return the whole navigation.
    const overview = row({ label: "Overview", id: "pages:overview", reference: "overview", detail: "Lifecycle · page" })
    const result = buildPaletteSections({
      query: readPaletteQuery("s"),
      filter: "all",
      recents: [],
      pages: [overview],
      agents: idleAgents,
    })
    expect(result.count).toBe(0)
  })

  it("ranks a label prefix above a label substring", () => {
    expect(build("s").navigable.map((entry) => entry.label)).toEqual(["Sessions", "Agents", "Memories"])
  })

  it("narrows rows with a declared field clause", () => {
    const pagesOnly = build("scope:pages")
    expect(pagesOnly.count).toBe(3)

    const noAgents = build("scope:agents")
    expect(noAgents.navigable).toEqual([])
  })

  it("ignores a reserved key instead of pretending it filtered", () => {
    const result = build("group:Operate")
    expect(result.sections.filter((section) => section.kind === "scope").map((section) => section.key)).toEqual([
      "pages",
    ])
    expect(result.count).toBe(3)
  })

  it("applies a field clause to agent rows too", () => {
    const active = build("status:active", "all", { rows: [agentRow], pending: false, failureMeta: null })
    expect(active.navigable.map((entry) => entry.label)).toEqual(["Support Concierge"])

    const paused = build("status:paused", "all", { rows: [agentRow], pending: false, failureMeta: null })
    expect(paused.navigable).toEqual([])
  })

  it("never hides a server match on a field the palette does not carry", () => {
    // `refund` is in the agent's description; the API matched it, the row's own
    // fields do not contain it. The row must still render.
    const result = build("refund", "all", { rows: [agentRow], pending: false, failureMeta: null })
    expect(result.navigable.map((entry) => entry.label)).toEqual(["Support Concierge"])
  })

  it("renders a failed Agents read in the Agents position, not as an empty result", () => {
    const result = build("support", "all", {
      rows: [],
      pending: false,
      failureMeta: "operator.agents.read.v1 · 503 · req_1",
    })
    expect(result.sections.map((section) => section.kind)).toEqual(["error", "unavailable"])
    expect(result.sections[0]).toMatchObject({ key: "agents", meta: "operator.agents.read.v1 · 503 · req_1" })
  })

  it("renders a pending Agents read instead of claiming no match", () => {
    const result = build("support", "all", { rows: [], pending: true, failureMeta: null })
    expect(result.sections[0]).toMatchObject({ kind: "pending", key: "agents" })
    expect(result.pending).toBe(true)
  })

  it("lists every unavailable scope with its contract when a query is typed", () => {
    const result = build("order")
    const block = result.sections.find((section) => section.kind === "unavailable")
    expect(block).toBeDefined()
    if (block?.kind !== "unavailable") throw new Error("expected an unavailable section")
    expect(block.scopes.map((scope) => scope.chip)).toEqual(["Sessions", "Memories", "Runs", "Directives", "Tools"])
    expect(block.scopes.every((scope) => scope.source.length > 0)).toBe(true)
  })

  it("shows only the selected unavailable scope", () => {
    const result = build("order", "memories")
    expect(result.sections.map((section) => section.kind)).toEqual(["unavailable"])
    if (result.sections[0]?.kind !== "unavailable") throw new Error("expected an unavailable section")
    expect(result.sections[0].scopes.map((scope) => scope.id)).toEqual(["memories"])
    expect(result.count).toBe(0)
  })

  it("does not search for a half-typed field", () => {
    const result = build("status:")
    expect(result.sections.map((section) => section.key)).toEqual(["pages"])
    expect(result.count).toBe(3)
  })
})
