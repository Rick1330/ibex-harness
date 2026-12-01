import { describe, expect, it } from "vitest"

import { parseQuery } from "../app/lib/query"

/**
 * Adversarial inputs for the query parser.
 *
 * `parseQuery` reads the `q` parameter of the address bar, so every input here
 * is attacker-controlled. The parser must stay linear in the input length.
 *
 * The bound is wall-clock and deliberately loose: the implementations these
 * cases were written against were quadratic by construction — the `OR` split
 * re-scanned the remainder of a whitespace run at every start position, and the
 * old scanner tested every character with a fresh regular expression — so at
 * 200k characters they took minutes, while the linear parser takes tens of
 * milliseconds. A 1.5 s ceiling therefore separates the two classes by orders of
 * magnitude without measuring the machine. The measured times are recorded on
 * each case's assertion message so a regression is visible in the failure.
 */

const BOUND_MS = 1_500
const SIZE = 200_000

function elapsed(run: () => void): number {
  const started = performance.now()
  run()
  return performance.now() - started
}

describe("query parser adversarial input", () => {
  it("stays linear on a long run of whitespace inside a group", () => {
    const input = `agent:(${" ".repeat(SIZE)})`
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    // The run is a single empty value, so the group is refused, as before.
    expect(result.errors).toEqual([{ raw: input, reason: "Empty group for field “agent”" }])
    expect(took, `whitespace run: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on a query that is only whitespace", () => {
    const input = " ".repeat(SIZE)
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    expect(result.state.clauses).toEqual([])
    expect(took, `whitespace query: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on one repeated character", () => {
    const input = "a".repeat(SIZE)
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    expect(result.state.clauses).toEqual([{ type: "text", value: input, phrase: false, negated: false }])
    expect(took, `repeated character: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on an unbalanced quote", () => {
    const input = `"${"a".repeat(SIZE)}`
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    expect(result.errors).toEqual([{ raw: input, reason: "Unterminated quote" }])
    expect(result.state.clauses).toEqual([{ type: "text", value: input, phrase: false, negated: false }])
    expect(took, `unbalanced quote: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on deeply nested parentheses", () => {
    const input = "(".repeat(SIZE)
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    // Unclosed groups stay free text, so the reader's typo narrows nothing.
    expect(result.state.clauses).toEqual([{ type: "text", value: input, phrase: false, negated: false }])
    expect(took, `nested parentheses: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on a long chain of OR separators", () => {
    const input = `agent:(${"a OR ".repeat(SIZE / 5)}b)`
    const started = performance.now()
    const result = parseQuery(input)
    const took = performance.now() - started

    const clause = result.state.clauses[0]
    expect(clause?.type).toBe("any")
    const values = clause?.type === "any" ? clause.values : []
    expect(values).toHaveLength(SIZE / 5 + 1)
    expect(values.at(-1)).toBe("b")
    expect(took, `OR chain: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("combines the two scans without turning either quadratic", () => {
    // Whitespace runs that do not contain `OR`, then one that does: the shape
    // that made the old split re-scan every run from every offset.
    const input = `agent:(${"  ".repeat(1_000)}x${" ".repeat(SIZE)} OR y)`
    expect(elapsed(() => parseQuery(input))).toBeLessThan(BOUND_MS)
  })
})

describe("OR separators keep the parser's documented behaviour", () => {
  const values = (text: string): string[] => {
    const clause = parseQuery(text).state.clauses[0]
    return clause?.type === "any" ? clause.values : []
  }

  it("splits on OR surrounded by whitespace", () => {
    expect(values("agent:(a OR b)")).toEqual(["a", "b"])
    expect(values("agent:(a  OR   b)")).toEqual(["a", "b"])
  })

  it("does not care about the keyword's case", () => {
    expect(values("agent:(a or b)")).toEqual(["a", "b"])
    expect(values("agent:(a Or b)")).toEqual(["a", "b"])
  })

  it("keeps a keyword that has whitespace on one side only", () => {
    expect(values("agent:(a ORb)")).toEqual(["a ORb"])
    expect(values("agent:(aOR b)")).toEqual(["aOR b"])
  })

  it("consumes the first separator and leaves the rest as a value", () => {
    // Two separators in a row: the second `OR` is a value, which is what the
    // pre-refactor `String#split` produced and what a round trip reproduces.
    expect(values("agent:(a OR OR b)")).toEqual(["a", "OR b"])
  })

  it("splits inside a quoted value, as the group grammar has always done", () => {
    // The group grammar has no quote state: `OR` inside a quoted value is a
    // separator. Pinned so a change to that is a deliberate contract change and
    // not a silent side effect of rewriting the split.
    expect(values('agent:("a OR b")')).toEqual(['"a', 'b"'])
  })

  it("refuses a group with no value", () => {
    expect(parseQuery("agent:( OR )").errors).toEqual([
      { raw: "agent:( OR )", reason: "Empty group for field “agent”" },
    ])
  })
})
