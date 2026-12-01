import { describe, expect, it } from "vitest"

import {
  createPredicate,
  fromQueryString,
  parseQuery,
  serialiseClause,
  serialiseQuery,
  toQueryString,
  toTokens,
  type QueryState,
} from "../app/lib/query"

const parse = (text: string): QueryState => parseQuery(text).state

describe("query parsing", () => {
  it("parses a field:value filter", () => {
    expect(parse("agent:support-concierge").clauses).toEqual([
      { type: "filter", field: "agent", value: "support-concierge", wildcard: false, negated: false },
    ])
  })

  it("parses negation", () => {
    expect(parse("-status:error").clauses).toEqual([
      { type: "filter", field: "status", value: "error", wildcard: false, negated: true },
    ])
  })

  it("parses an OR group", () => {
    expect(parse("agent:(support-concierge OR order-triage)").clauses).toEqual([
      { type: "any", field: "agent", values: ["support-concierge", "order-triage"], negated: false },
    ])
  })

  it("parses quoted values inside an OR group", () => {
    expect(parse('agent:("Support Concierge" OR "Order Triage")').clauses).toEqual([
      { type: "any", field: "agent", values: ["Support Concierge", "Order Triage"], negated: false },
    ])
  })

  it("parses has:field", () => {
    expect(parse("has:memory_extracted").clauses).toEqual([
      { type: "has", field: "memory_extracted", negated: false },
    ])
  })

  it("parses wildcards", () => {
    expect(parse("tool:lookup_*").clauses).toEqual([
      { type: "filter", field: "tool", value: "lookup_*", wildcard: true, negated: false },
    ])
  })

  it("parses numeric comparisons with units", () => {
    expect(parse("latency:>5s tokens:>=50k").clauses).toEqual([
      { type: "compare", field: "latency", op: ">", amount: 5, unit: "s", negated: false },
      { type: "compare", field: "tokens", op: ">=", amount: 50, unit: "k", negated: false },
    ])
  })

  it("parses quoted phrases and free text with implicit AND", () => {
    expect(parse('"where is my order" refund').clauses).toEqual([
      { type: "text", value: "where is my order", phrase: true, negated: false },
      { type: "text", value: "refund", phrase: false, negated: false },
    ])
  })

  it("lifts the reserved keys out of the clause list", () => {
    const state = parse("range:7d sort:-when group:agent view:errored user:u_4f2a")
    expect(state.range.preset).toBe("7d")
    expect(state.sort).toEqual({ field: "when", direction: "desc" })
    expect(state.group).toBe("agent")
    expect(state.view).toBe("errored")
    expect(state.clauses).toEqual([
      { type: "filter", field: "user", value: "u_4f2a", wildcard: false, negated: false },
    ])
  })

  it("reports an unterminated quote and keeps the text", () => {
    const result = parseQuery('"where is my order')
    expect(result.errors).toEqual([{ raw: '"where is my order', reason: "Unterminated quote" }])
    expect(result.state.clauses).toEqual([
      { type: "text", value: '"where is my order', phrase: false, negated: false },
    ])
  })

  it("reports a missing value and keeps the text", () => {
    const result = parseQuery("status:")
    expect(result.errors[0]?.reason).toBe("Missing value after “status:”")
    expect(result.state.clauses[0]).toMatchObject({ type: "text", value: "status:" })
  })

  it("reports an empty group", () => {
    const result = parseQuery("agent:()")
    expect(result.errors[0]?.reason).toBe("Empty group for field “agent”")
  })

  it("reports an unclosed group", () => {
    const result = parseQuery("agent:(a OR b")
    expect(result.errors.map((error) => error.reason)).toEqual(["Unclosed group"])
  })
})

describe("query serialisation", () => {
  const cases = [
    "agent:support-concierge",
    "-status:error",
    "agent:(support-concierge OR order-triage)",
    'agent:("Support Concierge" OR "Order Triage")',
    "has:memory_extracted",
    "-has:error",
    "tool:lookup_*",
    "latency:>5s",
    "tokens:>=50k",
    '"where is my order"',
    "refund",
  ]

  it.each(cases)("round-trips %s", (text) => {
    const state = parse(text)
    expect(serialiseQuery(state)).toBe(text)
    expect(parse(serialiseQuery(state))).toEqual(state)
  })

  it("round-trips the reserved keys", () => {
    const state = parse("range:7d from:2026-11-01 to:2026-11-02 sort:-when group:agent view:errored")
    expect(serialiseQuery(state)).toBe(
      "range:7d from:2026-11-01 to:2026-11-02 sort:-when group:agent view:errored",
    )
  })

  it("quotes a value that needs quoting", () => {
    expect(
      serialiseClause({ type: "filter", field: "user", value: "Jane Doe", wildcard: false, negated: false }),
    ).toBe('user:"Jane Doe"')
  })

  it("renders one token per clause", () => {
    expect(toTokens(parse('agent:order-triage -has:error "where is my order"'))).toEqual([
      { field: "agent", value: "order-triage", negated: false, kind: "filter" },
      { field: "has", value: "error", negated: true, kind: "has" },
      { field: "", value: "where is my order", negated: false, kind: "text" },
    ])
  })
})

describe("query URL state", () => {
  const state = parse(
    'agent:(support-concierge OR order-triage) -status:error has:memory_extracted "where is my order" tool:lookup_* latency:>5s range:24h sort:-when group:agent view:errored',
  )

  it("serialises to the documented parameter set", () => {
    const params = new URLSearchParams(toQueryString(state))
    expect([...params.keys()]).toEqual(["q", "range", "sort", "group", "view"])
    expect(params.get("range")).toBe("24h")
    expect(params.get("sort")).toBe("-when")
  })

  it("reproduces an identical state from the URL", () => {
    const roundTripped = fromQueryString(toQueryString(state))
    expect(roundTripped.errors).toEqual([])
    expect(roundTripped.state).toEqual(state)
  })

  it("accepts a leading question mark and an empty query string", () => {
    expect(fromQueryString(`?${toQueryString(state)}`).state).toEqual(state)
    expect(fromQueryString("").state).toEqual({
      clauses: [],
      range: { preset: null, from: null, to: null },
      sort: null,
      group: null,
      view: null,
    })
  })

  it("lets an explicit URL parameter win over the same key inside q", () => {
    const merged = fromQueryString("q=range%3A7d&range=24h")
    expect(merged.state.range.preset).toBe("24h")
  })

  it("keeps a value with spaces and an ampersand intact", () => {
    const value = parse('user:"Jane Doe & Co"')
    expect(fromQueryString(toQueryString(value)).state).toEqual(value)
  })
})

describe("query predicate", () => {
  const state = parse('agent:support-concierge latency:>5s tokens:>50k tool:lookup_* has:memory_extracted -status:error')
  const predicate = createPredicate<Record<string, unknown>>(state, {
    fields: { agent: "text", latency: "duration", tokens: "count", tool: "text", status: "text" },
    textFields: ["title", "snippet"],
  })

  const matching = {
    agent: "support-concierge",
    latency: "8.2 s",
    tokens: 61_200,
    tool: ["lookup_order", "reroute_parcel"],
    memory_extracted: 2,
    status: "ok",
    title: "Where is my order",
  }

  it("matches a row that satisfies every clause", () => {
    expect(predicate(matching)).toBe(true)
  })

  it("rejects a row failing one clause", () => {
    expect(predicate({ ...matching, status: "error" })).toBe(false)
    expect(predicate({ ...matching, latency: "2.2 s" })).toBe(false)
    expect(predicate({ ...matching, tokens: 15_500 })).toBe(false)
  })

  it("treats a scalar as a single-element list for list clauses", () => {
    expect(predicate({ ...matching, tool: "lookup_order" })).toBe(true)
  })

  it("negates a clause rather than the row", () => {
    const negated = createPredicate<Record<string, unknown>>(parse("-status:error"), {
      fields: { status: "text" },
    })
    expect(negated({ status: "ok" })).toBe(true)
    expect(negated({ status: "error" })).toBe(false)
  })

  it("does not match an undeclared field, so an unsupported filter cannot widen the result", () => {
    const undeclared = createPredicate<Record<string, unknown>>(parse("pii:true"), { fields: {} })
    expect(undeclared({ pii: true })).toBe(false)
  })

  it("does not match a unit that does not fit the field kind", () => {
    const wrongUnit = createPredicate<Record<string, unknown>>(parse("latency:>5j"), {
      fields: { latency: "duration" },
    })
    expect(wrongUnit({ latency: "9 s" })).toBe(false)
  })

  it("compares OR groups case-insensitively", () => {
    const any = createPredicate<Record<string, unknown>>(parse("agent:(support-concierge OR order-triage)"), {
      fields: { agent: "text" },
    })
    expect(any({ agent: "ORDER-TRIAGE" })).toBe(true)
    expect(any({ agent: "Refund Reviewer" })).toBe(false)
  })

  it("matches has: only when the value is present", () => {
    const has = createPredicate<Record<string, unknown>>(parse("has:error"), {})
    expect(has({ error: "provider_timeout" })).toBe(true)
    expect(has({ error: null })).toBe(false)
    expect(has({ errors: [] })).toBe(false)
  })

  it("matches free text over the declared text fields", () => {
    const text = createPredicate<Record<string, unknown>>(parse('"where is my order"'), {
      textFields: ["title"],
    })
    expect(text({ title: "Where is my order #48213?" })).toBe(true)
    expect(text({ title: "Reroute parcel" })).toBe(false)
  })

  it("anchors wildcards instead of matching a substring", () => {
    const wildcard = createPredicate<Record<string, unknown>>(parse("tool:lookup_*"), {
      fields: { tool: "text" },
    })
    expect(wildcard({ tool: "lookup_order" })).toBe(true)
    expect(wildcard({ tool: "xlookup_order" })).toBe(false)
  })

  it("resolves aliases", () => {
    const aliased = createPredicate<Record<string, unknown>>(parse("when:2026"), {
      fields: { when: "text" },
      aliases: { when: "started_at" },
    })
    expect(aliased({ started_at: "2026-11-01T10:00:00Z" })).toBe(true)
  })
})
