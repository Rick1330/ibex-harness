import { describe, expect, it } from "vitest"

import {
  MEMORY_SAVED_VIEWS,
  activeSavedView,
  buildMemoryFacets,
  buildMemoryRows,
  confidenceBucketOf,
  confidenceFacet,
  countWithoutClause,
  filterMemoryRowsByQuery,
  flagOf,
  groupMemoryRows,
  memoryFlagsFacet,
  parseMemoriesView,
  savedViewById,
  searchTextOf,
  serializeMemoriesView,
  setFieldValues,
  setSearchText,
  sortMemoryRows,
  toggleConfidenceBucket,
  toggleFacetValue,
  toggleFlag,
  unacceptableReason,
  type MemoryRowContent,
} from "../app/lib/memory-view"
import {
  MEMORY_STATUS_EXPLANATIONS,
  memoryRowKeyIntent,
  memorySegments,
  memorySessionHref,
  memoryStatusExplanation,
  toMemoryListRows,
} from "../app/lib/memory-list"
import { parseQuery } from "../app/lib/query"
import { OperatorAgentSchema, OperatorMemorySchema } from "../shared/operator/contracts"

const AGENT = "33333333-3333-4333-8333-333333333333"
const MEMORY = "44444444-4444-4444-8444-444444444444"
const OTHER = "55555555-5555-4555-8555-555555555555"
const SESSION = "88888888-8888-4888-8888-888888888888"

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

function memory(overrides: Record<string, unknown> = {}) {
  return OperatorMemorySchema.parse({
    id: MEMORY,
    agent_id: AGENT,
    session_id: SESSION,
    category: "preference",
    status: "active",
    source: "extracted",
    confidence: 0.93,
    usefulness_score: 0.5,
    content_tokens: 12,
    retrieval_count: 3,
    last_retrieved_at: "2026-11-24T11:50:44.000Z",
    pii_detected: false,
    pii_redacted: false,
    visibility: "agent",
    pinned: false,
    tags: ["refund", "payments"],
    lifecycle_revision: 2,
    tombstoned: false,
    expires_at: null,
    valid_from: "2026-11-24T11:42:12.000Z",
    valid_until: null,
    observed_at: "2026-11-24T11:42:12.000Z",
    created_at: "2026-11-24T11:42:12.000Z",
    updated_at: "2026-11-24T11:44:03.000Z",
    ...overrides,
  })
}

function content(overrides: Partial<MemoryRowContent> = {}): MemoryRowContent {
  return {
    memoryId: MEMORY,
    text: "Prefers parcels rerouted to the office address on weekdays.",
    redactionNote: "1 redacted field",
    captured: true,
    kind: "preference",
    state: "active",
    confidence: 0.93,
    createdAt: "2026-11-24T11:42:12.000Z",
    updatedAt: "2026-11-24T11:44:03.000Z",
    events: [],
    retrievalCount: 3,
    retrievals: [],
    ...overrides,
  }
}

function rows(contentBy: Map<string, MemoryRowContent> | null = null) {
  const memories = [
    memory(),
    memory({
      id: OTHER,
      category: "factual",
      status: "quarantined",
      source: "imported",
      confidence: 0.4,
      retrieval_count: 0,
      last_retrieved_at: null,
      pii_detected: true,
      pinned: true,
      session_id: null,
      tags: [],
      created_at: "2026-11-20T09:00:00.000Z",
      updated_at: "2026-11-20T09:00:00.000Z",
    }),
  ]
  return buildMemoryRows(memories, [agent], contentBy ?? new Map([[MEMORY, content()]]), false)
}

describe("memories URL state", () => {
  it("mirrors a link's status and category parameters as visible clauses", () => {
    const view = parseMemoriesView({ status: "quarantined", category: "preference" }, true)
    expect(view.live.status).toBe("quarantined")
    expect(view.live.category).toBe("preference")
    expect(view.query.clauses).toEqual([
      { type: "filter", field: "category", value: "preference", wildcard: false, negated: false },
      { type: "filter", field: "status", value: "quarantined", wildcard: false, negated: false },
    ])
  })

  it("serialises the request fields and the query layer into one URL", () => {
    const view = parseMemoriesView({ status: "quarantined" }, true)
    const params = serializeMemoriesView(view)
    expect(params.get("status")).toBe("quarantined")
    expect(params.get("q")).toBe("status:quarantined")
    expect(params.get("limit")).toBe("50")
  })

  it("refuses an unknown field or an out-of-range limit", () => {
    expect(() => parseMemoriesView({ status: "quarantined", limit: "101", demo: "0" }, true)).toThrow()
    expect(unacceptableReason({ demo: "0" })).toContain("unknown field")
    expect(unacceptableReason({ limit: "101" })).toContain("between 1 and 100")
  })

  it("keeps the fields that parse for a stale link and repairs the rest", () => {
    const view = parseMemoriesView({ status: "quarantined", limit: "101", demo: "0" }, false)
    expect(view.live.status).toBe("quarantined")
    expect(view.live.limit).toBe(50)
    const serialized = serializeMemoriesView(view)
    expect(serialized.get("status")).toBe("quarantined")
    expect(serialized.get("limit")).toBe("50")
    expect(serialized.has("demo")).toBe(false)
  })

  it("rejects a range that is empty or not a timestamp", () => {
    expect(() =>
      parseMemoriesView({ range: "custom", from: "2026-11-24T12:00:00Z", to: "2026-11-24T11:00:00Z" }, true),
    ).toThrow()
    expect(() => parseMemoriesView({ from: "yesterday" }, true)).toThrow()
  })

  it("keeps the query language fields on the URL", () => {
    const view = parseMemoriesView(
      {
        q: "category:(preference OR factual) has:pii",
        range: "24h",
        sort: "-confidence",
        group: "category",
        view: "pii",
      },
      true,
    )
    const serialized = serializeMemoriesView(view)
    expect(serialized.get("q")).toContain("category:(preference OR factual)")
    expect(serialized.get("range")).toBe("24h")
    expect(serialized.get("sort")).toBe("-confidence")
    expect(serialized.get("group")).toBe("category")
    expect(serialized.get("view")).toBe("pii")
  })

  it("writes several values as one any-of clause and clears them again", () => {
    const empty = parseQuery("").state
    const any = setFieldValues(empty, "category", ["preference", "factual"])
    expect(any.clauses).toEqual([
      { type: "any", field: "category", values: ["preference", "factual"], negated: false },
    ])
    expect(setFieldValues(any, "category", []).clauses).toHaveLength(0)
  })

  it("toggles a facet value without duplicating it", () => {
    const empty = parseQuery("").state
    const once = toggleFacetValue(empty, "source", "imported", true)
    const twice = toggleFacetValue(once, "source", "imported", false)
    expect(once.clauses).toHaveLength(1)
    expect(twice.clauses).toHaveLength(0)
  })
})

describe("memory flags and confidence", () => {
  it("encodes a flag as a has clause and clears it again", () => {
    const empty = parseQuery("").state
    const pii = toggleFlag(empty, "pii")
    expect(flagOf(pii, "pii")).toBe(true)
    expect(pii.clauses).toEqual([{ type: "has", field: "pii", negated: false }])
    expect(flagOf(toggleFlag(pii, "pii"), "pii")).toBe(false)
  })

  it("encodes a confidence bucket so it survives a URL round-trip", () => {
    const empty = parseQuery("").state
    const state = toggleConfidenceBucket(empty, "0.80-1.00")
    expect(confidenceBucketOf(state)).toBe("0.80-1.00")
    const roundTripped = parseMemoriesView({ q: "confidence:>=0.8" }, true).query
    expect(confidenceBucketOf(roundTripped)).toBe("0.80-1.00")
    expect(confidenceBucketOf(toggleConfidenceBucket(state, "0.80-1.00"))).toBeNull()
  })
})

describe("memory saved views", () => {
  it("gives every saved view a real clause set", () => {
    for (const view of MEMORY_SAVED_VIEWS) {
      const applied = view.apply(parseQuery("").state)
      expect(applied.view).toBe(view.id)
      if (view.id !== "all") expect(applied.clauses.length).toBeGreaterThan(0)
    }
  })

  it("marks a saved view inactive after a manual edit", () => {
    const pinned = savedViewById("pinned")!.apply(parseQuery("").state)
    expect(activeSavedView(pinned)).toBe("pinned")
    const edited = toggleFacetValue(pinned, "status", "quarantined", true)
    expect(activeSavedView({ ...edited, view: "pinned" })).toBeNull()
  })

  it("filters imports by source and explains the week window", () => {
    const imported = savedViewById("imported")!
    expect(imported.apply(parseQuery("").state).clauses).toEqual([
      { type: "filter", field: "source", value: "imported", wildcard: false, negated: false },
    ])
    expect(savedViewById("superseded_week")?.note).toContain("7 days")
  })
})

describe("memory rows and facets", () => {
  it("joins the proposed memory content to the row it names, and only that row", () => {
    const { rows: built } = rows()
    expect(built.find((row) => row.id === MEMORY)?.content?.text).toContain("office address")
    expect(built.find((row) => row.id === OTHER)?.content).toBeNull()
  })

  it("reads every list field from the served contract", () => {
    const [row] = toMemoryListRows([memory()], [agent])
    expect(row?.agentName).toBe("Support Agent")
    expect(row?.extractedFrom).toBe(`session ${SESSION.slice(0, 8)}…${SESSION.slice(-4)}`)
    expect(row?.confidenceLabel).toBe("0.93")
    expect(row?.retrievalLabel).toBe("3")
    expect(row?.neverRetrieved).toBe(false)
    expect(row?.imported).toBe(false)
  })

  it("filters by the query predicate, including negation and flags", () => {
    const { rows: built, predicates } = rows()
    expect(filterMemoryRowsByQuery(built, predicates, parseQuery("-status:quarantined").state).map((row) => row.id)).toEqual([
      MEMORY,
    ])
    expect(filterMemoryRowsByQuery(built, predicates, parseQuery("has:never_retrieved").state).map((row) => row.id)).toEqual([
      OTHER,
    ])
    expect(filterMemoryRowsByQuery(built, predicates, parseQuery("has:pii").state).map((row) => row.id)).toEqual([OTHER])
    expect(filterMemoryRowsByQuery(built, predicates, parseQuery("has:pinned").state).map((row) => row.id)).toEqual([OTHER])
  })

  it("never matches a field the predicate does not declare", () => {
    const { rows: built, predicates } = rows()
    expect(filterMemoryRowsByQuery(built, predicates, parseQuery("subject:me").state)).toHaveLength(0)
  })

  it("searches tags, source and the proposed text", () => {
    const { rows: built, predicates } = rows()
    expect(filterMemoryRowsByQuery(built, predicates, setSearchText(parseQuery("").state, "payments"))).toHaveLength(1)
    expect(filterMemoryRowsByQuery(built, predicates, setSearchText(parseQuery("").state, "imported"))).toHaveLength(1)
    expect(filterMemoryRowsByQuery(built, predicates, setSearchText(parseQuery("").state, "office address"))).toHaveLength(1)
    expect(searchTextOf(setSearchText(parseQuery("").state, " payments "))).toBe("payments")
  })

  it("applies an explicit window to created_at", () => {
    const { rows: built, predicates } = rows()
    const state = parseMemoriesView({ from: "2026-11-22T00:00:00Z", to: "2026-11-25T00:00:00Z" }, true).query
    expect(filterMemoryRowsByQuery(built, predicates, state).map((row) => row.id)).toEqual([MEMORY])
  })

  it("sorts by confidence ascending and retrievals descending", () => {
    const { rows: built } = rows()
    expect(sortMemoryRows(built, { field: "confidence", direction: "asc" })[0]?.id).toBe(OTHER)
    expect(sortMemoryRows(built, { field: "retrievals", direction: "desc" })[0]?.id).toBe(MEMORY)
  })

  it("groups by category in the board's order and allows no grouping", () => {
    const { rows: built } = rows()
    expect(groupMemoryRows(built, "category").map((group) => group.key)).toEqual(["factual", "preference"])
    expect(groupMemoryRows(built, "none")).toHaveLength(1)
  })

  it("counts facet values against the current result and keeps the selected value visible", () => {
    const { rows: built, predicates } = rows()
    const state = parseQuery("status:quarantined").state
    const facets = buildMemoryFacets(built, predicates, state)
    const status = facets.find((facet) => facet.field === "status")
    expect(status?.values.find((value) => value.value === "quarantined")?.count).toBe(1)
    expect(facets.find((facet) => facet.field === "tag")).toBeUndefined()
    const unfiltered = buildMemoryFacets(built, predicates, parseQuery("").state)
    expect(unfiltered.find((facet) => facet.field === "tag")?.values.map((value) => value.value)).toContain("refund")
  })

  it("reports the flags and the observed confidence range", () => {
    const { rows: built, predicates } = rows()
    const flags = memoryFlagsFacet(built, predicates, parseQuery("").state)
    expect(flags.values.find((value) => value.value === "pii")?.count).toBe(1)
    expect(flags.values.find((value) => value.value === "never_retrieved")?.count).toBe(1)
    const facet = confidenceFacet(built, predicates, parseQuery("").state)
    expect(facet.rangeLabel).toBe("0.40 – 0.93")
    expect(facet.values.find((value) => value.value === "0.00-0.50")?.count).toBe(1)
  })

  it("says how many rows removing the last clause would restore", () => {
    const { rows: built, predicates } = rows()
    expect(countWithoutClause(built, predicates, parseQuery("status:quarantined").state, 0)).toBe(2)
  })

  it("describes segments from the loaded statuses only", () => {
    const { rows: built } = rows()
    expect(memorySegments(built).map((segment) => segment.count)).toEqual([2, 1, 1])
  })
})

describe("memory preview helpers", () => {
  it("explains all six served statuses and labels merged_into as merged", () => {
    expect(Object.keys(MEMORY_STATUS_EXPLANATIONS).sort()).toEqual([
      "active",
      "archived",
      "deleted",
      "merged_into",
      "quarantined",
      "superseded",
    ])
    for (const status of Object.keys(MEMORY_STATUS_EXPLANATIONS) as (keyof typeof MEMORY_STATUS_EXPLANATIONS)[]) {
      expect(memoryStatusExplanation(status), status).toMatch(/[A-Za-z]/)
    }
    expect(memoryStatusExplanation("merged_into").startsWith("Merged:")).toBe(true)
  })

  it("only links the sessions a row actually carries", () => {
    expect(memorySessionHref(null)).toBeNull()
    expect(memorySessionHref(SESSION)).toBe(`/sessions/${SESSION}`)
    expect(memorySessionHref("a/b")).toBe("/sessions/a%2Fb")
  })

  it("maps row keys to selection/open and leaves controls alone", () => {
    const plain = { closest: () => null }
    const control = { closest: () => ({}) }
    expect(memoryRowKeyIntent("Enter", plain)).toBe("open")
    expect(memoryRowKeyIntent(" ", plain)).toBe("select")
    expect(memoryRowKeyIntent("Spacebar", plain)).toBe("select")
    expect(memoryRowKeyIntent("j", plain)).toBeNull()
    expect(memoryRowKeyIntent("Enter", control)).toBeNull()
    expect(memoryRowKeyIntent(" ", control)).toBeNull()
    expect(memoryRowKeyIntent("Enter", null)).toBe("open")
  })
})
