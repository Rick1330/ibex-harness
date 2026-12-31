import { describe, expect, it } from "vitest"

import {
  DIRECTIVE_LIST_CONTRACT,
  DIRECTIVE_OPTIONAL_COLUMNS,
  DIRECTIVE_SAVED_VIEWS,
  DIRECTIVE_SORT_FIELDS,
  activeSavedView,
  buildDirectiveFacets,
  countWithoutClause,
  describeDirectiveReadFailure,
  directiveAuthStatus,
  directiveColumnVisible,
  directiveFailureMeta,
  directiveHref,
  directiveKpis,
  directiveRangeLabel,
  filterDirectiveRows,
  groupDirectiveRows,
  parseDirectivesView,
  presetWindow,
  savedViewById,
  serializeDirectivesView,
  setFieldValues,
  sortDirectiveRows,
  stateClause,
  toDirectiveRows,
  toggleDirectiveColumn,
  toggleFacetValue,
  unacceptableDirectiveReason,
} from "../app/lib/directive-view"
import { parseQuery } from "../app/lib/query"
import { OperatorDirectivePageSchema } from "../shared/operator/contracts"
import { serializeLiveDirectiveListQuery } from "../shared/operator/directive-query"

const AGENT_A = "11111111-1111-4111-8111-111111111111"
const AGENT_B = "22222222-2222-4222-8222-222222222222"
const DIRECTIVE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
const DIRECTIVE_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

const OBSERVED = "2026-11-30T12:00:00.000Z"

const page = OperatorDirectivePageSchema.parse({
  data: [
    {
      id: DIRECTIVE_A,
      agent_id: AGENT_A,
      agent_name: "Support Concierge",
      agent_slug: "support-concierge",
      is_active: true,
      injection_mode: "system_first",
      active_version_num: 4,
      version_count: 4,
      last_version_at: "2026-11-29T09:00:00.000Z",
      updated_at: "2026-11-29T09:00:00.000Z",
    },
    {
      id: DIRECTIVE_B,
      agent_id: AGENT_B,
      agent_name: "Order Triage",
      agent_slug: "order-triage",
      is_active: false,
      injection_mode: "user_prepend",
      active_version_num: null,
      version_count: 2,
      last_version_at: "2026-10-02T08:00:00.000Z",
      updated_at: "2026-10-02T08:00:00.000Z",
    },
  ],
  pagination: { has_more: true, next_cursor: "cursor-2", prev_cursor: null, total_count: null },
  observed_at: OBSERVED,
})

const built = toDirectiveRows(page)

describe("directives URL state", () => {
  it("round-trips the frozen request fields exactly", () => {
    const state = parseDirectivesView({ state: "active", agent_id: AGENT_A, cursor: "c1", limit: "25" }, true)
    expect(state.live).toEqual({ state: "active", agentId: AGENT_A, cursor: "c1", limit: 25 })
    // The BFF still receives the codec it always did, in its fixed order.
    expect(serializeLiveDirectiveListQuery(state.live).toString()).toBe(
      `limit=25&state=active&agent_id=${AGENT_A}&cursor=c1`,
    )
  })

  it("defaults to the first page with no filters", () => {
    const state = parseDirectivesView({}, true)
    expect(state.live).toEqual({ state: "all", agentId: null, cursor: null, limit: 50 })
    expect(state.query.clauses).toEqual([])
    expect(serializeDirectivesView(state).toString()).toBe("limit=50")
  })

  it("mirrors the state request field as a visible clause", () => {
    const state = parseDirectivesView({ state: "inactive" }, true)
    expect(state.query.clauses).toEqual([stateClause("off")])
    expect(serializeDirectivesView(state).get("q")).toBe("state:off")
    // The request field keeps the API's vocabulary; only the clause is renamed.
    expect(serializeDirectivesView(state).get("state")).toBe("inactive")
  })

  it("keeps the query layer beside the request layer", () => {
    const state = parseDirectivesView(
      {
        state: "active",
        q: "agent:support versions:>2",
        range: "7d",
        sort: "-versions",
        group: "state",
        view: "active",
      },
      true,
    )
    const params = serializeDirectivesView(state)
    expect(params.get("state")).toBe("active")
    expect(params.get("sort")).toBe("-versions")
    expect(params.get("group")).toBe("state")
    expect(params.get("range")).toBe("7d")
    expect(parseDirectivesView(Object.fromEntries(params), true)).toEqual(state)
  })

  it("rejects a link it cannot reproduce, and keeps the fields that parse", () => {
    expect(unacceptableDirectiveReason({ demo: "0" })).toBe('unknown field “demo”')
    expect(unacceptableDirectiveReason({ state: "draining" })).toBe('unknown state “draining”')
    expect(unacceptableDirectiveReason({ agent_id: "agt_1" })).toBe("agent_id is not a UUID")
    expect(unacceptableDirectiveReason({ sort: "size" })).toBe('unknown sort “size”')
    expect(unacceptableDirectiveReason({ group: "owner" })).toBe('unknown grouping “owner”')
    expect(unacceptableDirectiveReason({ view: "mine" })).toBe('unknown view “mine”')
    expect(unacceptableDirectiveReason({ from: "2026-11-30T00:00:00Z", to: "2026-11-29T00:00:00Z" })).toBe(
      "the range is empty",
    )
    expect(() => parseDirectivesView({ demo: "0" }, true)).toThrow()
    expect(parseDirectivesView({ state: "active", limit: "101", demo: "0" }, false).live).toEqual({
      state: "active",
      agentId: null,
      cursor: null,
      limit: 50,
    })
  })
})

describe("directive rows and figures", () => {
  it("reads the pointer as live and never claims a version for an inactive row", () => {
    const [active, inactive] = built.rows
    expect(active?.state).toBe("live")
    expect(active?.published).toBe("yes")
    expect(active?.activeVersionNum).toBe(4)
    expect(inactive?.state).toBe("off")
    expect(inactive?.published).toBe("no")
    expect(inactive?.lastVersionLabel).toBe("02 Oct")
  })

  it("counts only served values and nothing when the clock is missing", () => {
    const kpis = directiveKpis(built.rows, OBSERVED)
    expect(kpis.map((kpi) => `${kpi.label}=${kpi.value}`)).toEqual([
      "Directives=2",
      "Versions=6",
      "Updated, 7 d=1",
      "Sessions on live=Not exposed",
      "Unpinned sessions=Not exposed",
    ])
    expect(kpis.filter((kpi) => kpi.unserved).map((kpi) => kpi.label)).toEqual([
      "Sessions on live",
      "Unpinned sessions",
    ])
    // Without an observation time the figure cannot be measured, so it is 0,
    // not a guess against the wall clock.
    expect(directiveKpis(built.rows, null).find((kpi) => kpi.label === "Updated, 7 d")?.value).toBe("0")
  })

  it("filters, sorts and groups over the loaded page", () => {
    const all = parseDirectivesView({}, true)
    const active = parseDirectivesView({ q: "state:live" }, true)
    expect(filterDirectiveRows(built.rows, built.predicates, active.query)).toHaveLength(1)
    expect(filterDirectiveRows(built.rows, built.predicates, all.query)).toHaveLength(2)

    // A substring is not a value: `state:active` must not match `inactive`.
    const substring = parseDirectivesView({ q: "state:active" }, true)
    expect(filterDirectiveRows(built.rows, built.predicates, substring.query)).toHaveLength(0)

    const published = parseDirectivesView({ q: "published:no" }, true)
    expect(filterDirectiveRows(built.rows, built.predicates, published.query).map((row) => row.id)).toEqual([
      DIRECTIVE_B,
    ])

    const sorted = sortDirectiveRows(built.rows, { field: "agent", direction: "asc" })
    expect(sorted.map((row) => row.agentSlug)).toEqual(["order-triage", "support-concierge"])

    const grouped = groupDirectiveRows(built.rows, "state")
    expect(grouped.map((group) => `${group.label}:${group.rows.length}`)).toEqual(["Active:1", "Inactive:1"])
    expect(groupDirectiveRows(built.rows, null)).toHaveLength(1)
  })

  it("counts rows without a clause so an empty state can offer one undo", () => {
    const state = parseDirectivesView({ q: "agent:support-concierge state:live" }, true).query
    expect(countWithoutClause(built.rows, built.predicates, state, 0)).toBe(1)
    expect(countWithoutClause(built.rows, built.predicates, state, 1)).toBe(1)
  })

  it("builds facets with counts and selection, keeping a selected zero visible", () => {
    const state = parseDirectivesView({ q: "agent:support-concierge" }, true).query
    const facets = buildDirectiveFacets(built.rows, built.predicates, state)
    expect(facets.map((facet) => facet.label)).toEqual(["State", "Agent", "Injection mode", "Published version"])
    // The facet counts against the current result, so the empty state is hidden
    // here; with no agent filter both states are listed.
    const scopedState = facets.find((facet) => facet.field === "state")
    expect(scopedState?.values.map((value) => `${value.value}:${value.label}:${value.count}`)).toEqual(["live:Active:1"])
    const unscoped = buildDirectiveFacets(built.rows, built.predicates, parseDirectivesView({}, true).query)
    expect(unscoped.find((facet) => facet.field === "state")?.values.map((value) => `${value.value}:${value.count}`)).toEqual([
      "live:1",
      "off:1",
    ])
    const agents = facets.find((facet) => facet.field === "agent")
    expect(agents?.values.map((value) => `${value.value}:${value.label}:${value.count}:${value.selected}`)).toEqual([
      "support-concierge:Support Concierge:1:true",
      "order-triage:Order Triage:1:false",
    ])
    const injection = unscoped.find((facet) => facet.field === "injection")
    expect(injection?.values.map((value) => value.value)).toEqual(["system_first", "user_prepend"])
    const published = unscoped.find((facet) => facet.field === "published")
    expect(published?.values.map((value) => `${value.value}:${value.count}`)).toEqual(["yes:1", "no:1"])

    const toggled = toggleFacetValue(state, "agent", "order-triage", true)
    expect(toggled.view).toBeNull()
    expect(filterDirectiveRows(built.rows, built.predicates, toggled)).toHaveLength(2)
  })

  it("keeps saved views honest: each is a real filter state", () => {
    for (const view of DIRECTIVE_SAVED_VIEWS) {
      const state = view.apply(parseDirectivesView({}, true).query)
      expect(state.view).toBe(view.id)
      expect(activeSavedView(state)).toBe(view.id)
      // Every view is reproducible through the URL.
      expect(parseDirectivesView(Object.fromEntries(serializeDirectivesView({ live: parseDirectivesView({}, true).live, query: state })), true).query.clauses).toEqual(state.clauses)
    }
    // No view is offered for a state the contract cannot express: "rolled back"
    // needs the newest version number, which the list does not carry.
    expect(savedViewById("rolled_back")).toBeNull()
  })

  it("resolves a preset against the newest loaded update, not the wall clock", () => {
    expect(presetWindow(null, "7d")).toBeNull()
    expect(presetWindow("2026-11-29T09:00:00.000Z", "24h")).toEqual({
      from: "2026-11-28T09:00:00.000Z",
      to: "2026-11-29T09:00:00.000Z",
    })
    expect(directiveRangeLabel({ preset: null, from: null, to: null })).toBe("All updates")
    expect(directiveRangeLabel({ preset: "30d", from: null, to: null })).toBe("Last 30 d")
    expect(directiveRangeLabel({ preset: "custom", from: "a", to: "b" })).toBe("Custom range")
  })

  it("sorts only by declared fields", () => {
    expect([...DIRECTIVE_SORT_FIELDS]).toEqual(["updated", "agent", "versions", "live"])
    const parsed = parseQuery("versions:>3")
    expect(filterDirectiveRows(built.rows, built.predicates, { ...parseDirectivesView({}, true).query, ...parsed.state })[0]?.id).toBe(
      DIRECTIVE_A,
    )
  })
})

describe("directive columns and route", () => {
  it("declares both optional columns visible by default and toggles them", () => {
    const defaultColumns = DIRECTIVE_OPTIONAL_COLUMNS.map((column) => column.id)
    expect(defaultColumns).toEqual(["sessions", "latency"])
    expect(directiveColumnVisible(defaultColumns, "sessions")).toBe(true)
    expect(directiveColumnVisible(defaultColumns, "latency")).toBe(true)

    const withoutSessions = toggleDirectiveColumn(defaultColumns, "sessions")
    expect(withoutSessions).toEqual(["latency"])
    expect(directiveColumnVisible(withoutSessions, "sessions")).toBe(false)
    expect(directiveColumnVisible(withoutSessions, "latency")).toBe(true)
    expect(toggleDirectiveColumn(withoutSessions, "sessions")).toEqual(["latency", "sessions"])
  })

  it("builds the detail route with the list return path", () => {
    expect(directiveHref(DIRECTIVE_A, "/directives?limit=50")).toBe(
      `/directives/${DIRECTIVE_A}?return=${encodeURIComponent("/directives?limit=50")}`,
    )
  })
})

describe("directive read failure", () => {
  it("classifies a refusal and a dependency failure differently", () => {
    const refused = describeDirectiveReadFailure({
      statusCode: 403,
      data: { error: { code: "FORBIDDEN", message: "no grant", request_id: "req_1" } },
    })
    expect(refused.status).toBe(403)
    expect(directiveAuthStatus(refused)).toBe(403)
    expect(directiveFailureMeta(refused)).toBe(`${DIRECTIVE_LIST_CONTRACT} · 403 · req_1`)

    const down = describeDirectiveReadFailure({
      statusCode: 503,
      data: { error: { code: "OPERATOR_API_UNREACHABLE", message: "down" } },
    })
    expect(directiveAuthStatus(down)).toBeNull()
    expect(directiveFailureMeta(down)).toBe(`${DIRECTIVE_LIST_CONTRACT} · 503 · request id not returned`)

    expect(directiveFailureMeta(null)).toBe(DIRECTIVE_LIST_CONTRACT)
    expect(describeDirectiveReadFailure(new Error("boom")).status).toBeNull()
  })

  it("keeps a set of values as one any-clause", () => {
    const state = setFieldValues(parseDirectivesView({}, true).query, "injection", ["system_first", "user_prepend"])
    expect(state.clauses).toEqual([
      { type: "any", field: "injection", values: ["system_first", "user_prepend"], negated: false },
    ])
  })
})
