import { describe, expect, it } from "vitest"

import {
  activeAgentSavedView,
  agentColumnVisible,
  agentListViewString,
  agentPreviewFacts,
  agentTagOptions,
  AGENT_OPTIONAL_COLUMNS,
  AGENT_SAVED_VIEWS,
  buildAgentListKpis,
  buildAgentRows,
  DEFAULT_AGENT_COLUMNS,
  groupAgentRows,
  isAcceptableAgentListUrl,
  parseAgentListState,
  parseAgentMemoriesTab,
  parseAgentSessionsTab,
  serializeAgentListState,
  serializeAgentTabState,
  toggleAgentColumn,
  unacceptableAgentListReason,
} from "../app/lib/agent-view"
import { AGENT_ACTIVITY_FIXTURE } from "../app/lib/agent-content"
import { OperatorAgentSchema, OperatorDirectiveSummarySchema, OperatorOverviewSchema } from "../shared/operator/contracts"

const AGENT = "33333333-3333-4333-8333-333333333333"
const OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

function agent(overrides: Record<string, unknown> = {}) {
  return OperatorAgentSchema.parse({
    id: AGENT,
    slug: "support-agent",
    name: "Support Agent",
    description: null,
    status: "active",
    default_provider: "openai",
    default_model: "gpt-4.1",
    tags: ["prod", "support"],
    total_sessions: 42,
    total_memories: 7,
    total_tokens_used: 901_234,
    last_active_at: "2026-11-24T11:00:00.000Z",
    created_at: "2026-11-01T00:00:00.000Z",
    updated_at: "2026-11-24T11:00:00.000Z",
    ...overrides,
  })
}

function overview(activeUsers = 14) {
  return OperatorOverviewSchema.parse({
    schema_version: "operator.overview.v1",
    org_id: "c1d2e3f4-a5b6-47c8-9d0e-1f2a3b4c5d6e",
    org_name: "Acme",
    org_slug: "acme",
    org_status: "active",
    counts: { active_users: activeUsers, agents: 24, active_agents: 19 },
    observed_at: "2026-11-24T12:00:00.000Z",
    completeness: "complete",
  })
}

function directive(overrides: Record<string, unknown> = {}) {
  return OperatorDirectiveSummarySchema.parse({
    id: "11111111-1111-4111-8111-111111111111",
    agent_id: AGENT,
    agent_name: "Support Agent",
    agent_slug: "support-agent",
    is_active: true,
    injection_mode: "system_first",
    active_version_num: 4,
    version_count: 4,
    last_version_at: "2026-11-18T09:00:00.000Z",
    updated_at: "2026-11-18T09:00:00.000Z",
    ...overrides,
  })
}

describe("agent list URL state", () => {
  it("defaults to the provider grouping and the first page", () => {
    const state = parseAgentListState({})
    expect(state.group).toBe("provider")
    expect(state.live.limit).toBe(50)
    expect(state.live.search).toBeNull()
  })

  it("round-trips the request and presentation fields", () => {
    const state = parseAgentListState({
      search: "support",
      status: "active",
      tags: "prod,support",
      limit: "25",
      cursor: "abc",
      group: "status",
      view: "active",
    })
    const params = serializeAgentListState(state)
    expect(params.get("search")).toBe("support")
    expect(params.get("status")).toBe("active")
    expect(params.get("tags")).toBe("prod,support")
    expect(params.get("group")).toBe("status")
    expect(params.get("view")).toBe("active")
    expect(agentListViewString(state)).toContain("limit=25")
  })

  it("refuses a URL it cannot reproduce, and names why", () => {
    expect(unacceptableAgentListReason({ status: "retired" })).toContain("unknown status")
    expect(unacceptableAgentListReason({ limit: "101" })).toContain("limit")
    expect(unacceptableAgentListReason({ group: "team" })).toContain("unknown grouping")
    expect(unacceptableAgentListReason({ agent_id: AGENT })).toContain("unknown field")
    expect(isAcceptableAgentListUrl({ search: "x", group: "provider" })).toBe(true)
  })

  it("keeps the fields that parse when the URL is not reproducible", () => {
    const state = parseAgentListState({ search: "support", status: "retired", limit: "500" })
    expect(state.live.search).toBe("support")
    expect(state.live.status).toBeNull()
    expect(state.live.limit).toBe(50)
  })

  it("lists the tags that occur on the page, once", () => {
    expect(agentTagOptions([agent(), agent({ id: OTHER, tags: ["prod", "billing"] })])).toEqual([
      "billing",
      "prod",
      "support",
    ])
  })
})

describe("agent rows and grouping", () => {
  const rows = buildAgentRows(
    [
      agent(),
      agent({ id: OTHER, slug: "billing-agent", name: "Billing Agent", status: "paused", default_provider: "google" }),
    ],
    [directive()],
    (slug) => AGENT_ACTIVITY_FIXTURE.agents[slug] ?? null,
  )

  it("joins the live directive pointer and the proposed activity by slug", () => {
    expect(rows[0]?.directiveVersion).toBe(4)
    expect(rows[0]?.activity).toBeNull()
    expect(rows[0]?.tokensLabel).toBe("901k")
    expect(rows[1]?.directiveVersion).toBeNull()
  })

  it("groups by provider or status, and keeps the API order for none", () => {
    expect(groupAgentRows(rows, "provider").map((group) => group.label)).toEqual(["google", "openai"])
    expect(groupAgentRows(rows, "status").map((group) => group.label)).toEqual(["Active", "Paused"])
    expect(groupAgentRows(rows, "none")).toHaveLength(1)
  })
})

describe("agent list columns and preview", () => {
  const rows = buildAgentRows([agent()], [directive()], () => null)

  it("tracks the served optional columns without changing their canonical order", () => {
    expect(AGENT_OPTIONAL_COLUMNS.map((column) => column.id)).toEqual(["tokens", "directive", "provider", "model"])
    expect(DEFAULT_AGENT_COLUMNS).toEqual(["tokens", "directive", "provider", "model"])
    expect(agentColumnVisible(DEFAULT_AGENT_COLUMNS, "tokens")).toBe(true)
    expect(toggleAgentColumn(DEFAULT_AGENT_COLUMNS, "provider")).toEqual(["tokens", "directive", "model"])
    expect(toggleAgentColumn(["model"], "provider")).toEqual(["provider", "model"])
  })

  it("shows only served preview facts, including the live directive pointer", () => {
    const facts = agentPreviewFacts(rows[0]!, false)
    const byLabel = Object.fromEntries(facts.map((fact) => [fact.label, fact.value]))
    expect(byLabel).toEqual({
      Provider: "openai",
      Model: "gpt-4.1",
      Tags: "prod, support",
      Sessions: "42",
      Memories: "7",
      Tokens: "901,234",
      "Last active": "24 Nov 2026, 11:00 UTC",
      Directive: "v4",
    })
    expect(facts.some((fact) => /error rate|latency|24 h/i.test(fact.label))).toBe(false)
    expect(agentPreviewFacts(rows[0]!, true).find((fact) => fact.label === "Directive")?.value).toBe(
      "read unavailable",
    )
  })
})

describe("agent list key figures and saved views", () => {
  const orgSpark = {
    sessionsLabel: "2,931",
    sessionsDelta: "+3.8%",
    tokensLabel: "28.4M",
    tokensDelta: "+6%",
    sessionsSpark: [1, 2, 3],
    tokensSpark: [4, 5, 6],
  }

  it("uses the overview counts when the live read resolves", () => {
    const kpis = buildAgentListKpis({ agents: [agent()], overview: overview(), orgSpark })
    expect(kpis.map((kpi) => kpi.label)).toEqual([
      "Agents",
      "Active users",
      "Sessions, 24 h",
      "Tokens, 24 h",
      "Not active",
    ])
    expect(kpis[0]?.value).toBe("24")
    expect(kpis[1]?.value).toBe("14")
    expect(kpis[4]?.value).toBe("5")
    expect(kpis[0]?.helper).toBe("19 active")
    expect(kpis[2]?.helper).toBeUndefined()
    expect(kpis[4]?.helper).toBe("paused, suspended, archived")
  })

  it("marks only the two 24-hour figures as proposed, so a sample is not read as live", () => {
    const kpis = buildAgentListKpis({ agents: [agent()], overview: overview(), orgSpark })
    expect(kpis.filter((kpi) => kpi.proposed).map((kpi) => kpi.id)).toEqual(["sessions", "tokens"])
    expect(kpis.find((kpi) => kpi.id === "sessions")?.spark).toEqual(orgSpark.sessionsSpark)
    expect(kpis.find((kpi) => kpi.id === "tokens")?.spark).toEqual(orgSpark.tokensSpark)
    expect(kpis.filter((kpi) => kpi.id === "agents" || kpi.id === "active_users" || kpi.id === "not_active")
      .every((kpi) => !kpi.proposed)).toBe(true)
  })

  it("falls back to the page's own counts and says so", () => {
    const kpis = buildAgentListKpis({ agents: [agent()], overview: null, orgSpark })
    expect(kpis[0]?.value).toBe("1")
    expect(kpis[1]?.value).toBe("Not exposed")
    expect(kpis[1]?.helper).toBe("not exposed")
    expect(kpis[4]?.helper).toBe("paused, suspended, archived")
  })

  it("matches a saved view only while its status still holds", () => {
    const active = AGENT_SAVED_VIEWS.find((view) => view.id === "active")!
    const state = active.apply(parseAgentListState({}))
    expect(activeAgentSavedView(state)).toBe("active")
    expect(activeAgentSavedView({ ...state, live: { ...state.live, search: "x" } })).toBeNull()
  })

  it("clears manual search and tags when a saved view is applied", () => {
    const active = AGENT_SAVED_VIEWS.find((view) => view.id === "active")!
    const state = active.apply(parseAgentListState({ search: "support", tags: "prod,beta", view: "all" }))
    expect(state.live.search).toBeNull()
    expect(state.live.tags).toEqual([])
    expect(state.live.status).toBe("active")
    expect(activeAgentSavedView(state)).toBe("active")
  })

  it("refuses an unknown saved view in a hand-edited URL", () => {
    expect(() => parseAgentListState({ view: "bogus" }, true)).toThrow(/unknown view/)
    expect(parseAgentListState({ view: "bogus" }).view).toBeNull()
  })
})

describe("agent tab URL state", () => {
  it("refuses agent_id: the agent is the route", () => {
    expect(() => parseAgentSessionsTab({ agent_id: AGENT }, true)).toThrow(/unknown field/)
  })

  it("keeps the query language and the cursor page", () => {
    const state = parseAgentSessionsTab({
      q: "status:error latency:>10s",
      sort: "-latency",
      group: "status",
      cursor: "abc",
      limit: "25",
    })
    expect(state.query.clauses).toHaveLength(2)
    expect(state.query.group).toBe("status")
    expect(state.live).toEqual({ cursor: "abc", limit: 25 })
    expect(serializeAgentTabState(state).get("cursor")).toBe("abc")
    expect(serializeAgentTabState(state).get("q")).toContain("status:error")
  })

  it("defaults the memories tab to a flat table", () => {
    expect(parseAgentMemoriesTab({}).query.group).toBe("none")
    expect(parseAgentMemoriesTab({ group: "category" }).query.group).toBe("category")
    expect(() => parseAgentMemoriesTab({ group: "agent" }, true)).toThrow(/unknown grouping/)
  })
})
