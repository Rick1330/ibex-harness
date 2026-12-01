import { describe, expect, it } from "vitest"

import {
  SESSION_SAVED_VIEWS,
  activeSavedView,
  buildSessionFacets,
  buildSessionRows,
  compactCount,
  countWithoutClause,
  filterSessionRowsByQuery,
  groupSessionRows,
  latencyBucketOf,
  latencyFacet,
  memoryActivityOf,
  parseSessionsView,
  savedViewById,
  searchTextOf,
  serializeSessionsView,
  setFieldValues,
  setSearchText,
  sortSessionRows,
  toggleFacetValue,
  toggleLatencyBucket,
  toggleMemoryActivity,
  type SessionRowContent,
} from "../app/lib/session-view"
import { parseQuery, type QueryState } from "../app/lib/query"
import { OperatorAgentSchema, OperatorSessionRecordSchema } from "../shared/operator/contracts"

const AGENT = "33333333-3333-4333-8333-333333333333"
const SESSION = "77777777-7777-4777-8777-777777777777"
const OTHER_SESSION = "88888888-8888-4888-8888-888888888888"

const agent = OperatorAgentSchema.parse({
  id: AGENT,
  slug: "support-agent",
  name: "Support Agent",
  description: null,
  status: "active",
  default_provider: "openai",
  default_model: "gpt-4.1",
  tags: [],
  total_sessions: 2,
  total_memories: 3,
  total_tokens_used: 100,
  last_active_at: "2026-11-24T11:00:00.000Z",
  created_at: "2026-11-01T00:00:00.000Z",
  updated_at: "2026-11-24T11:00:00.000Z",
})

function session(overrides: Record<string, unknown> = {}) {
  return OperatorSessionRecordSchema.parse({
    id: SESSION,
    agent_id: AGENT,
    external_id: "ext-a-1",
    status: "completed",
    model: "gpt-4.1",
    provider: "openai",
    directive_version_id: null,
    turn_count: 4,
    total_input_tokens: 10_000,
    total_output_tokens: 39_400,
    total_latency_ms: 4_900,
    last_extracted_turn: 3,
    lifecycle_revision: 1,
    evidence_fence_version: 1,
    created_at: "2026-11-24T11:00:00.000Z",
    updated_at: "2026-11-24T11:46:00.000Z",
    completed_at: "2026-11-24T11:46:00.000Z",
    ...overrides,
  })
}

function content(overrides: Partial<SessionRowContent> = {}): SessionRowContent {
  return {
    sessionId: SESSION,
    title: "Where is my order #48213? It was due Friday.",
    snippet: "Order #48213 left the depot on Thursday.",
    tools: ["lookup_order", "reroute_parcel", "issue_refund"],
    recalledCount: 3,
    recalls: [
      { turnIndex: 0, memoryId: "mem_d2f79fa2", rank: 1, injected: true },
      { turnIndex: 1, memoryId: "mem_d2f79fa2", rank: 1, injected: true },
      { turnIndex: 1, memoryId: "mem_a41c07e5", rank: 2, injected: false },
    ],
    calls: [
      { turnIndex: 0, name: "lookup_order", status: "ok" },
      { turnIndex: 1, name: "reroute_parcel", status: "ok" },
    ],
    firstUserMessage: { content: "Where is my order #48213?", at: "2026-11-24T11:41:03.000Z", redacted: false },
    lastAssistantMessage: { content: "It is out for delivery.", at: "2026-11-24T11:46:00.000Z", redacted: false },
    contentMode: "full_content",
    audited: true,
    ...overrides,
  }
}

function rows(contentBy: Map<string, SessionRowContent> | null = null) {
  const sessions = [session(), session({ id: OTHER_SESSION, status: "error", external_id: "ext-a-2", total_latency_ms: 41_000 })]
  return buildSessionRows(
    sessions,
    [agent],
    contentBy ?? new Map([[SESSION, content()]]),
    "metadata_only",
    { [AGENT]: "full_content" },
    false,
  )
}

describe("sessions URL state", () => {
  it("mirrors a link's status parameter as a visible clause", () => {
    const view = parseSessionsView({ status: "completed", limit: "50" }, true)
    expect(view.live.status).toBe("completed")
    expect(view.query.clauses).toEqual([
      { type: "filter", field: "status", value: "completed", wildcard: false, negated: false },
    ])
  })

  it("round-trips a status link without adding request fields it did not carry", () => {
    const view = parseSessionsView({ status: "completed" }, true)
    expect(serializeSessionsView(view).get("status")).toBe("completed")
    expect(serializeSessionsView(view).get("q")).toBe("status:completed")
  })

  it("refuses a link with an unknown field or an out-of-range limit", () => {
    expect(() => parseSessionsView({ status: "error", limit: "101", demo: "0" }, true)).toThrow()
  })

  it("keeps the fields that parse for a stale link and repairs the rest", () => {
    const view = parseSessionsView({ status: "error", limit: "101", demo: "0" }, false)
    expect(view.live.status).toBe("error")
    expect(view.live.limit).toBe(50)
    expect(view.query.clauses.some((clause) => clause.type === "filter" && clause.field === "status")).toBe(true)
    expect(serializeSessionsView(view).get("limit")).toBe("50")
    expect(serializeSessionsView(view).has("demo")).toBe(false)
  })

  it("rejects a range that is empty or not a timestamp", () => {
    expect(() =>
      parseSessionsView({ range: "custom", from: "2026-11-24T12:00:00Z", to: "2026-11-24T11:00:00Z" }, true),
    ).toThrow()
    expect(() => parseSessionsView({ from: "yesterday" }, true)).toThrow()
  })

  it("keeps the query language fields on the URL", () => {
    const view = parseSessionsView(
      {
        q: 'status:error agent:(support-concierge OR order-triage)',
        range: "24h",
        sort: "-latency",
        group: "agent",
        view: "errored",
      },
      true,
    )
    const serialized = serializeSessionsView(view)
    expect(serialized.get("q")).toContain("agent:(support-concierge OR order-triage)")
    expect(serialized.get("range")).toBe("24h")
    expect(serialized.get("sort")).toBe("-latency")
    expect(serialized.get("group")).toBe("agent")
    expect(serialized.get("view")).toBe("errored")
  })

  it("adds a clause when a status is set and removes it when cleared", () => {
    const empty: QueryState = parseQuery("").state
    const withStatus = setFieldValues(empty, "status", ["error"])
    expect(withStatus.clauses).toHaveLength(1)
    const cleared = setFieldValues(withStatus, "status", [])
    expect(cleared.clauses).toHaveLength(0)
  })

  it("writes several values as one any-of clause", () => {
    const empty = parseQuery("").state
    expect(setFieldValues(empty, "agent", ["a", "b"]).clauses).toEqual([
      { type: "any", field: "agent", values: ["a", "b"], negated: false },
    ])
  })
})

describe("sessions facets and saved views", () => {
  it("toggles a facet value without duplicating it", () => {
    const empty = parseQuery("").state
    const once = toggleFacetValue(empty, "status", "completed", true)
    const twice = toggleFacetValue(once, "status", "completed", false)
    expect(once.clauses).toHaveLength(1)
    expect(twice.clauses).toHaveLength(0)
  })

  it("encodes memory activity as has/negated-has clauses", () => {
    const empty = parseQuery("").state
    expect(memoryActivityOf(toggleMemoryActivity(empty, "extracted"))).toBe("extracted")
    expect(memoryActivityOf(toggleMemoryActivity(empty, "recalled"))).toBe("recalled")
    expect(memoryActivityOf(toggleMemoryActivity(empty, "neither"))).toBe("neither")
    // Selecting the same value again clears it.
    expect(memoryActivityOf(toggleMemoryActivity(toggleMemoryActivity(empty, "recalled"), "recalled"))).toBeNull()
  })

  it("encodes a latency bucket so it survives a URL round-trip", () => {
    const empty = parseQuery("").state
    const state = toggleLatencyBucket(empty, "1s-to-10s")
    expect(latencyBucketOf(state)).toBe("1s-to-10s")
    const roundTripped = parseSessionsView({ q: "latency:>=1s -latency:>10s" }, true).query
    expect(latencyBucketOf(roundTripped)).toBe("1s-to-10s")
  })

  it("gives every saved view a real clause set", () => {
    for (const view of SESSION_SAVED_VIEWS) {
      const applied = view.apply(parseQuery("").state)
      expect(applied.view).toBe(view.id)
      if (view.id !== "all") expect(applied.clauses.length).toBeGreaterThan(0)
    }
  })

  it("marks a saved view inactive after a manual edit", () => {
    const errored = savedViewById("errored")!.apply(parseQuery("").state)
    expect(activeSavedView(errored)).toBe("errored")
    const edited = toggleFacetValue(errored, "status", "completed", true)
    expect(activeSavedView({ ...edited, view: "errored" })).toBeNull()
  })

  it("explains that the Mine view needs an identity the contract lacks", () => {
    expect(savedViewById("mine")?.note).toContain("does not carry")
  })
})

describe("sessions rows and facets", () => {
  it("joins the proposed conversation to the row it names, and only that row", () => {
    const { rows: built } = rows()
    expect(built.find((row) => row.id === SESSION)?.content?.title).toContain("48213")
    expect(built.find((row) => row.id === OTHER_SESSION)?.content).toBeNull()
  })

  it("sums input and output tokens and compacts them", () => {
    expect(compactCount(49_400)).toBe("49.4k")
    expect(compactCount(999)).toBe("999")
    expect(compactCount(1_250_000)).toBe("1.3m")
  })

  it("filters by the query predicate, including a negated status", () => {
    const { rows: built, predicates } = rows()
    const state = parseQuery("-status:error").state
    expect(filterSessionRowsByQuery(built, predicates, state).map((row) => row.id)).toEqual([SESSION])
  })

  it("never matches a field the predicate does not declare", () => {
    const { rows: built, predicates } = rows()
    expect(filterSessionRowsByQuery(built, predicates, parseQuery("user:me").state)).toHaveLength(0)
  })

  it("searches the proposed title and the contract's external id", () => {
    const { rows: built, predicates } = rows()
    expect(filterSessionRowsByQuery(built, predicates, setSearchText(parseQuery("").state, "48213"))).toHaveLength(1)
    expect(filterSessionRowsByQuery(built, predicates, setSearchText(parseQuery("").state, "ext-a-1"))).toHaveLength(1)
    expect(searchTextOf(setSearchText(parseQuery("").state, " 48213 "))).toBe("48213")
  })

  it("applies an explicit window to the loaded rows", () => {
    const { rows: built, predicates } = rows()
    const state = parseSessionsView(
      { from: "2026-11-24T11:30:00Z", to: "2026-11-24T12:00:00Z" },
      true,
    ).query
    expect(filterSessionRowsByQuery(built, predicates, state)).toHaveLength(2)
    const later = parseSessionsView({ from: "2026-11-24T11:50:00Z" }, true).query
    expect(filterSessionRowsByQuery(built, predicates, later)).toHaveLength(0)
  })

  it("sorts by latency descending by default and by tokens ascending on request", () => {
    const { rows: built } = rows()
    const desc = sortSessionRows(built, { field: "latency", direction: "desc" })
    expect(desc[0]!.id).toBe(OTHER_SESSION)
    const asc = sortSessionRows(built, { field: "tokens", direction: "asc" })
    expect(asc).toHaveLength(2)
  })

  it("groups by status and by agent with counts", () => {
    const { rows: built } = rows()
    expect(groupSessionRows(built, "status").map((group) => group.key)).toEqual(["completed", "error"])
    expect(groupSessionRows(built, "agent")).toHaveLength(1)
    expect(groupSessionRows(built, null)).toHaveLength(1)
  })

  it("counts facet values against the current result and keeps the selected value visible", () => {
    const { rows: built, predicates } = rows()
    const state = parseQuery("status:error").state
    const facets = buildSessionFacets(built, predicates, state)
    const status = facets.find((facet) => facet.field === "status")
    expect(status?.values.find((value) => value.value === "error")?.count).toBe(1)
    expect(status?.values.find((value) => value.value === "completed")?.count).toBe(1)
    // The tool facet counts the current result: under status:error only the row
    // with no proposed transcript is in scope, so there is no tool to offer.
    expect(facets.find((facet) => facet.field === "tool")).toBeUndefined()
    const unfiltered = buildSessionFacets(built, predicates, parseQuery("").state)
    const tools = unfiltered.find((facet) => facet.field === "tool")
    expect(tools?.values.map((value) => value.value)).toContain("lookup_order")
  })

  it("reports the observed latency range and bucket counts", () => {
    const { rows: built, predicates } = rows()
    const facet = latencyFacet(built, predicates, parseQuery("").state)
    expect(facet.rangeLabel).toContain("4.9 s")
    expect(facet.values.find((value) => value.value === "over-10s")?.count).toBe(1)
  })

  it("says how many rows removing the last clause would restore", () => {
    const { rows: built, predicates } = rows()
    const query = parseQuery("status:error").state
    expect(countWithoutClause(built, predicates, query, 0)).toBe(2)
  })
})
