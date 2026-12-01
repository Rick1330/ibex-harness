import { describe, expect, it } from "vitest"
import { Bot, Compass } from "@lucide/vue"

import type { PaletteRow } from "../app/lib/search-model"
import { compareRows, groupByScope, highlight, rankRows, scoreRow } from "../app/lib/search-rank"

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

describe("scoreRow", () => {
  it("ranks an exact label above a prefix above a substring above the detail", () => {
    const exact = row({ label: "sessions" })
    const prefix = row({ label: "Sessions list" })
    const wordPrefix = row({ label: "All sessions" })
    const substring = row({ label: "All resessions" })
    const detail = row({ label: "Overview", detail: "sessions · page" })

    expect(scoreRow(exact, ["sessions"])).toBeGreaterThan(scoreRow(prefix, ["sessions"]))
    expect(scoreRow(prefix, ["sessions"])).toBe(scoreRow(wordPrefix, ["sessions"]))
    expect(scoreRow(wordPrefix, ["sessions"])).toBeGreaterThan(scoreRow(substring, ["sessions"]))
    expect(scoreRow(substring, ["sessions"])).toBeGreaterThan(scoreRow(detail, ["sessions"]))
    expect(scoreRow(detail, ["sessions"])).toBeGreaterThan(0)
  })

  it("ranks a label prefix above a word prefix", () => {
    expect(scoreRow(row({ label: "Videos" }), ["vid"])).toBeGreaterThan(
      scoreRow(row({ label: "Evidence" }), ["vid"]),
    )
  })

  it("scores a term found nowhere as zero without dropping the row", () => {
    const rows = [row({ label: "Sessions" }), row({ label: "Overview" })]
    expect(scoreRow(rows[1]!, ["sessions"])).toBe(0)
    expect(rankRows(rows, ["sessions"])).toHaveLength(2)
  })

  it("sums every term", () => {
    expect(scoreRow(row({ label: "Sessions" }), ["sessions", "sess"])).toBeGreaterThan(
      scoreRow(row({ label: "Sessions" }), ["sessions"]),
    )
  })
})

describe("rankRows", () => {
  it("braeks a score tie with recency, newest first", () => {
    const older = row({ label: "Support", recency: "2026-11-01T00:00:00Z" })
    const newer = row({ label: "Support", recency: "2026-11-29T00:00:00Z", id: "pages:support-2" })
    expect(rankRows([older, newer], ["support"]).map((entry) => entry.id)).toEqual([
      "pages:support-2",
      "pages:support",
    ])
  })

  it("sorts a row without a timestamp after rows with one", () => {
    const dated = row({ label: "Support", recency: "2026-11-01T00:00:00Z" })
    const undated = row({ label: "Support", id: "pages:support-undated" })
    expect(rankRows([undated, dated], ["support"])[0]?.id).toBe("pages:support")
  })

  it("is deterministic when score and recency tie", () => {
    const rows = [row({ label: "Beta", id: "b" }), row({ label: "alpha", id: "a" }), row({ label: "Gamma", id: "c" })]
    const first = rankRows(rows, ["a"]).map((entry) => entry.id)
    const second = rankRows([...rows].reverse(), ["a"]).map((entry) => entry.id)
    expect(first).toEqual(["a", "b", "c"])
    expect(second).toEqual(first)
  })

  it("keeps the input order when there is no term", () => {
    const rows = [row({ label: "Zeta", id: "z" }), row({ label: "Alpha", id: "a" })]
    expect(rankRows(rows, []).map((entry) => entry.id)).toEqual(["z", "a"])
  })

  it("compares two rows consistently in both directions", () => {
    const left = row({ label: "Sessions" })
    const right = row({ label: "Sessions list" })
    expect(Math.sign(compareRows(left, right, ["sessions"]))).toBe(
      -Math.sign(compareRows(right, left, ["sessions"])),
    )
  })
})

describe("groupByScope", () => {
  it("returns the board's group order regardless of input order", () => {
    const rows = [
      row({ label: "Sessions", scope: "pages" }),
      row({ label: "Support Concierge", scope: "agents", icon: Bot }),
      row({ label: "Memories", scope: "pages" }),
    ]
    expect(groupByScope(rows).map((group) => group.scope)).toEqual(["agents", "pages"])
  })

  it("keeps the ranking inside a group", () => {
    const rows = rankRows(
      [
        row({ label: "All sessions", scope: "pages" }),
        row({ label: "Sessions", scope: "pages" }),
      ],
      ["sessions"],
    )
    expect(groupByScope(rows)[0]?.rows.map((entry) => entry.label)).toEqual(["Sessions", "All sessions"])
  })
})

describe("highlight", () => {
  it("returns one plain segment when nothing matches", () => {
    expect(highlight("Overview", ["zzz"])).toEqual([{ text: "Overview", match: false }])
    expect(highlight("Overview", [])).toEqual([{ text: "Overview", match: false }])
  })

  it("marks the matched part, case-insensitively", () => {
    expect(highlight("Order Triage", ["order"])).toEqual([
      { text: "Order", match: true },
      { text: " Triage", match: false },
    ])
  })

  it("prefers the longest term", () => {
    expect(highlight("order", ["or", "order"])).toEqual([{ text: "order", match: true }])
  })

  it("marks every occurrence", () => {
    expect(highlight("mem memories", ["mem"])).toEqual([
      { text: "mem", match: true },
      { text: " ", match: false },
      { text: "mem", match: true },
      { text: "ories", match: false },
    ])
  })
})
