import { describe, expect, it } from "vitest"

import { clausesForValues } from "../app/lib/query"

/**
 * `clausesForValues` was lifted out of the three index view models, which each
 * replaced a field's clauses the same way. These cases pin the behaviour that
 * moved: an empty list clears, one value is a visible `filter` token, several
 * are one `any` group, duplicates collapse in first-seen order, and a wildcard
 * is still marked as one.
 */
describe("clausesForValues", () => {
  it("produces no clause for an empty selection", () => {
    expect(clausesForValues("agent", [])).toEqual([])
  })

  it("produces one filter clause for a single value", () => {
    expect(clausesForValues("agent", ["support-concierge"])).toEqual([
      { type: "filter", field: "agent", value: "support-concierge", wildcard: false, negated: false },
    ])
  })

  it("marks a wildcard value, so the predicate anchors it", () => {
    expect(clausesForValues("tool", ["lookup_*"])).toEqual([
      { type: "filter", field: "tool", value: "lookup_*", wildcard: true, negated: false },
    ])
  })

  it("groups several values into one any-of clause", () => {
    expect(clausesForValues("agent", ["a", "b"])).toEqual([
      { type: "any", field: "agent", values: ["a", "b"], negated: false },
    ])
  })

  it("collapses duplicates in first-seen order", () => {
    expect(clausesForValues("agent", ["b", "a", "b"])).toEqual([
      { type: "any", field: "agent", values: ["b", "a"], negated: false },
    ])
    expect(clausesForValues("agent", ["a", "a"])).toEqual([
      { type: "filter", field: "agent", value: "a", wildcard: false, negated: false },
    ])
  })
})
