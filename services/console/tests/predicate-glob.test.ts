import { describe, expect, it } from "vitest"

import { compileTextMatcher, compileWildcard, createPredicate } from "../app/lib/query/predicate"
import { parseQuery } from "../app/lib/query"

/**
 * Wildcard matching in the predicate.
 *
 * `q` comes from the address bar, and the Sessions list evaluates it during
 * render, so both the semantics and the cost are a contract:
 *
 * - `*` is anchored, case-insensitive, and matches any run (including none);
 *   every other character is literal. `wildcardToRegExp` used to be the
 *   implementation, so the reference matcher below is that expression, kept in
 *   the test to diff the two over a corpus.
 * - The matcher is linear. The reference below is the one that must not come
 *   back: a `.*` per star lets `.test()` backtrack exponentially, so a short
 *   pattern with many stars and a non-matching suffix freezes the page on a
 *   value the reader's own data can hold.
 */

/** The implementation this replaces, kept only as the semantic reference. */
function referenceWildcard(pattern: string): RegExp {
  const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, String.raw`\$&`).replaceAll("*", ".*")
  return new RegExp(`^${escaped}$`, "i")
}

const CORPUS: Array<[pattern: string, text: string]> = []
for (const pattern of [
  "*",
  "**",
  "a",
  "a*",
  "*a",
  "*a*",
  "lookup_*",
  "*_order",
  "look*order",
  "a*b*c",
  "*a*b",
  "a*b*",
  "ab*cd*ef",
  "*ab*cd",
  "A*",
  "*B*",
  "[abc]*",
  "a+b",
  "a.b",
  "(x)*",
  "a|b",
  "a$",
  "^a",
  "\\a",
  "",
  "* *",
  "a b*",
]) {
  for (const text of [
    "",
    "a",
    "ab",
    "abc",
    "abcabc",
    "aabbcc",
    "lookup_order",
    "lookup_order_v2",
    "xlookup_order",
    "ABC",
    "a\nb",
    "abc\n",
    "\nabc",
    "[abc]xyz",
    "a+b",
    "a.b",
    "(x)(y)",
    "a|b",
    "a$b",
    "^ab",
    "\\abc",
    "a b c",
  ]) {
    CORPUS.push([pattern, text])
  }
}

describe("wildcard semantics", () => {
  it("matches exactly what the generated expression matched", () => {
    for (const [pattern, text] of CORPUS) {
      expect(compileWildcard(pattern)(text), `${pattern} against ${JSON.stringify(text)}`).toBe(
        referenceWildcard(pattern).test(text),
      )
    }
  })

  it("anchors at both ends instead of matching a substring", () => {
    const predicate = createPredicate<Record<string, unknown>>(parseQuery("tool:lookup_*").state, {
      fields: { tool: "text" },
    })
    expect(predicate({ tool: "lookup_order" })).toBe(true)
    expect(predicate({ tool: "xlookup_order" })).toBe(false)
    // The prefix is literal, so the underscore is part of the match.
    expect(predicate({ tool: "lookup" })).toBe(false)
    expect(predicate({ tool: "lookup_" })).toBe(true)
  })

  it("treats every character except `*` as a literal", () => {
    expect(compileWildcard("a.b*")(`a.b${"x".repeat(3)}`)).toBe(true)
    expect(compileWildcard("a.b*")("axb")).toBe(false)
    expect(compileWildcard("a+b")("a+b")).toBe(true)
    expect(compileWildcard("a+b")("aab")).toBe(false)
  })

  it("matches a star against an empty run", () => {
    expect(compileWildcard("*")(  "")).toBe(true)
    expect(compileWildcard("a*b")("ab")).toBe(true)
    expect(compileWildcard("a*b")("aXb")).toBe(true)
    expect(compileWildcard("a**b")("ab")).toBe(true)
  })

  it("does not let a star cross a line break", () => {
    expect(compileWildcard("*")("a\nb")).toBe(false)
    expect(compileWildcard("a*b")("a\nb")).toBe(false)
    expect(compileWildcard("a*")("a\nb")).toBe(false)
  })
})

/**
 * The adversarial cases. Each is a pattern of a few dozen characters that the
 * generated expression handles by backtracking, and a value of 200k characters
 * of ordinary text.
 *
 * The 1.5 s ceiling is the same one the query-parser hardening tests use, for
 * the same reason: the old implementation takes minutes (the star count is the
 * exponent), the linear one takes single-digit milliseconds, so the bound
 * separates the two classes by orders of magnitude without measuring the
 * machine. Each measurement is on the assertion message.
 */
const BOUND_MS = 1_500
const SIZE = 200_000

function elapsed(run: () => void): number {
  const started = performance.now()
  run()
  return performance.now() - started
}

describe("wildcard matching adversarial input", () => {
  it("stays linear on many stars followed by a suffix that cannot match", () => {
    const pattern = "*a*a*a*a*a*a*a*a*a*a*b"
    const value = "a".repeat(SIZE)
    const matches = compileTextMatcher(pattern, true)
    let matched = true
    const took = elapsed(() => {
      matched = matches(value)
    })
    expect(matched).toBe(false)
    expect(took, `many stars, no match: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on a thousand stars over a long non-matching value", () => {
    const pattern = `${"*".repeat(1_000)}x`
    const value = "a".repeat(SIZE)
    const matches = compileTextMatcher(pattern, true)
    let matched = true
    const took = elapsed(() => {
      matched = matches(value)
    })
    expect(matched).toBe(false)
    expect(took, `1000 stars: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on the same pattern against a long matching value", () => {
    const pattern = `${"*".repeat(1_000)}x`
    const value = `${"a".repeat(SIZE)}x`
    const matches = compileTextMatcher(pattern, true)
    let matched = false
    const took = elapsed(() => {
      matched = matches(value)
    })
    expect(matched).toBe(true)
    expect(took, `1000 stars, match: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear on one long value against many short starred patterns", () => {
    const value = "a".repeat(SIZE)
    const patterns = Array.from({ length: 200 }, (_, index) => `*${"a".repeat(index % 7)}*b*`)
    const took = elapsed(() => {
      for (const pattern of patterns) compileTextMatcher(pattern, true)(value)
    })
    expect(took, `200 crossed patterns: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })

  it("stays linear when the query is rendered through the predicate", () => {
    const predicate = createPredicate<Record<string, unknown>>(parseQuery("tool:*a*a*a*a*a*a*a*b").state, {
      fields: { tool: "text" },
    })
    const value = "a".repeat(SIZE)
    const took = elapsed(() => {
      expect(predicate({ tool: value })).toBe(false)
    })
    expect(took, `predicate over a 200k value: ${took.toFixed(1)} ms`).toBeLessThan(BOUND_MS)
  })
})
