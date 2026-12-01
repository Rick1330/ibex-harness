import { describe, expect, it } from "vitest"

import {
  applyCompletion,
  isAwaitingValue,
  readPaletteQuery,
  removeLastClause,
  searchTextFor,
  splitEditableTail,
  suggestionsFor,
  valuesFor,
} from "../app/lib/search-query"

const model = (raw: string) => readPaletteQuery(raw)

describe("splitEditableTail", () => {
  it("keeps the last fragment editable", () => {
    expect(splitEditableTail("agent:support ord")).toEqual({ committed: "agent:support", fragment: "ord" })
  })

  it("commits everything when the text ends with a space", () => {
    expect(splitEditableTail("agent:support ")).toEqual({ committed: "agent:support", fragment: "" })
  })

  it("does not split inside a quoted phrase", () => {
    expect(splitEditableTail('"where is my order" x')).toEqual({
      committed: '"where is my order"',
      fragment: "x",
    })
  })

  it("does not split inside an OR group", () => {
    expect(splitEditableTail('agent:("Support Concierge" OR "Order Triage") t')).toEqual({
      committed: 'agent:("Support Concierge" OR "Order Triage")',
      fragment: "t",
    })
  })

  it("treats an unterminated quote as one fragment", () => {
    expect(splitEditableTail('order "where is')).toEqual({ committed: "order", fragment: '"where is' })
  })

  it("handles empty input", () => {
    expect(splitEditableTail("")).toEqual({ committed: "", fragment: "" })
  })
})

describe("readPaletteQuery", () => {
  it("renders committed clauses as tokens", () => {
    expect(model("agent:support ord").tokens).toEqual([
      { field: "agent", value: "support", negated: false, kind: "filter" },
    ])
  })

  it("reports errors in the committed text only", () => {
    expect(model("agent: ord").errors.map((error) => error.raw)).toEqual(["agent:"])
    expect(model("agent:sup").errors).toEqual([])
  })

  it("does not treat a half-typed field as a clause", () => {
    const query = model("status:")
    expect(query.state.clauses).toEqual([])
    expect(query.terms).toEqual([])
    expect(isAwaitingValue("status:")).toBe(true)
  })

  it("collects free text and filter values as terms", () => {
    expect(model("order agent:(a OR b) -status:error").terms).toEqual(["order", "a", "b", "error"])
  })

  it("keeps structured clauses apart from free text for the server-filtered scope", () => {
    const query = model("support status:active")
    expect(query.state.clauses).toHaveLength(2)
    expect(query.structured.clauses).toEqual([
      { type: "filter", field: "status", value: "active", wildcard: false, negated: false },
    ])
  })

  it("uses the last value as the fragment", () => {
    expect(model("support").fragment).toBe("support")
    expect(model("support status:active").fragment).toBe("status:active")
  })
})

describe("suggestionsFor", () => {
  const values = { status: ["active", "paused"], agent: ["Support Concierge"], tag: ["billing"] }

  it("offers field names for a bare fragment", () => {
    const suggestions = suggestionsFor(model("sta"), { values })
    expect(suggestions.map((suggestion) => suggestion.label)).toEqual(["status:"])
    expect(suggestions[0]?.replaceWith).toBe("status:")
  })

  it("offers values for a half-typed field", () => {
    const suggestions = suggestionsFor(model("status:a"), { values })
    expect(suggestions.map((suggestion) => suggestion.label)).toEqual(["status:active"])
    expect(suggestions[0]?.replaceWith).toBe("status:active ")
  })

  it("quotes a value that needs it, through the parser's own serialiser", () => {
    const suggestions = suggestionsFor(model("agent:sup"), { values })
    expect(suggestions[0]?.replaceWith).toBe('agent:"Support Concierge" ')
  })

  it("offers nothing for an empty fragment or an unknown field", () => {
    expect(suggestionsFor(model(""), { values })).toEqual([])
    expect(suggestionsFor(model("nope:x"), { values })).toEqual([])
  })

  it("prefixes the static vocabulary and de-duplicates loaded values", () => {
    expect(valuesFor("scope", { values: { scope: ["agents", "custom"] } })[0]).toBe("sessions")
    expect(valuesFor("scope", { values: { scope: ["agents", "custom"] } })).toContain("custom")
    const scopeValues = valuesFor("scope", { values: { scope: ["agents"] } })
    expect(scopeValues.filter((value) => value === "agents")).toHaveLength(1)
  })
})

describe("completion and editing", () => {
  it("replaces the fragment and keeps the committed clauses", () => {
    const query = model("support sta")
    expect(applyCompletion(query, { id: "", field: "status", value: null, label: "status:", replaceWith: "status:" })).toBe(
      "support status:",
    )
  })

  it("completes into an empty field", () => {
    const query = model("sta")
    expect(applyCompletion(query, { id: "", field: "status", value: null, label: "status:", replaceWith: "status:" })).toBe(
      "status:",
    )
  })

  it("drops the last committed clause", () => {
    expect(removeLastClause("agent:support status:active")).toBe("agent:support")
    expect(removeLastClause("agent:support")).toBe("")
  })

  it("builds the Agents search text from the free text only", () => {
    // A filter value is not a search term: sending `active` would ask the server
    // to match that word in an agent's name or description.
    expect(searchTextFor(model("support status:active"))).toBe("support")
    expect(searchTextFor(model("support"))).toBe("support")
    expect(searchTextFor(model('"where is my order"'))).toBe("where is my order")
    expect(searchTextFor(model(""))).toBeNull()
    expect(searchTextFor(model("status:"))).toBeNull()
  })

  it("does not search for a negated phrase", () => {
    expect(searchTextFor(model('-"legacy bot" order'))).toBe("order")
    expect(searchTextFor(model('-"legacy bot"'))).toBeNull()
  })
})
