import { describe, expect, it } from "vitest"

import {
  activeOptionId,
  clampIndex,
  INITIAL_PALETTE_STATE,
  moveIndex,
  optionElementId,
  reducePalette,
  resultSummary,
  type PaletteState,
} from "../app/lib/search-reducer"

const open: PaletteState = { open: true, query: "ord", activeIndex: 2, filter: "agents" }

describe("moveIndex", () => {
  it("wraps at both ends", () => {
    expect(moveIndex(0, -1, 3)).toBe(2)
    expect(moveIndex(2, 1, 3)).toBe(0)
    expect(moveIndex(1, 1, 3)).toBe(2)
  })

  it("stays at zero when there is nothing to move through", () => {
    expect(moveIndex(4, 1, 0)).toBe(0)
    expect(moveIndex(0, -1, 0)).toBe(0)
  })
})

describe("clampIndex", () => {
  it("keeps an index inside the list", () => {
    expect(clampIndex(9, 3)).toBe(2)
    expect(clampIndex(-2, 3)).toBe(0)
    expect(clampIndex(1, 0)).toBe(0)
  })
})

describe("reducePalette", () => {
  it("starts closed and empty", () => {
    expect(INITIAL_PALETTE_STATE).toEqual({ open: false, query: "", activeIndex: 0, filter: "all" })
  })

  it("opens on a clean slate", () => {
    expect(reducePalette({ ...open, open: false }, { type: "open" }, 10)).toEqual({
      open: true,
      query: "",
      activeIndex: 0,
      filter: "all",
    })
  })

  it("closes back to the initial state", () => {
    expect(reducePalette(open, { type: "close" }, 5)).toEqual(INITIAL_PALETTE_STATE)
  })

  it("toggles: ⌘K closes an open palette and opens a closed one", () => {
    expect(reducePalette(open, { type: "toggle" }, 5)).toEqual(INITIAL_PALETTE_STATE)
    expect(reducePalette(INITIAL_PALETTE_STATE, { type: "toggle" }, 5).open).toBe(true)
  })

  it("resets the active row when the query changes", () => {
    expect(reducePalette(open, { type: "query", value: "order" }, 5).activeIndex).toBe(0)
  })

  it("resets the active row when the scope changes", () => {
    const next = reducePalette(open, { type: "filter", scope: "memories" }, 5)
    expect(next.activeIndex).toBe(0)
    expect(next.filter).toBe("memories")
  })

  it("moves with the current result count and wraps", () => {
    const atEnd = { ...open, activeIndex: 4 }
    expect(reducePalette(atEnd, { type: "move", delta: 1 }, 5).activeIndex).toBe(0)
    expect(reducePalette(open, { type: "move", delta: 1 }, 5).activeIndex).toBe(3)
    expect(reducePalette(open, { type: "move", delta: -1 }, 5).activeIndex).toBe(1)
  })

  it("does not move when there are no results", () => {
    expect(reducePalette(open, { type: "move", delta: 1 }, 0).activeIndex).toBe(0)
  })

  it("clamps a pointer activation to the list", () => {
    expect(reducePalette(open, { type: "activate", index: 99 }, 4).activeIndex).toBe(3)
    expect(reducePalette(open, { type: "activate", index: -1 }, 4).activeIndex).toBe(0)
  })

  it("returns the same state for an unrelated action type", () => {
    expect(reducePalette(open, { type: "activate", index: 1 }, 5).query).toBe("ord")
  })
})

describe("active descendant", () => {
  const rows = [{ id: "pages:sessions" }, { id: "agents:9f2c" }]

  it("names the active row element", () => {
    expect(activeOptionId(rows, 1)).toBe("ix-palette-option-agents-9f2c")
  })

  it("is null when there is nothing to point at", () => {
    expect(activeOptionId([], 0)).toBeNull()
  })

  it("builds a valid element id from a stable row id", () => {
    expect(optionElementId("pages:sessions")).toBe("ix-palette-option-pages-sessions")
  })
})

describe("resultSummary", () => {
  it("reads the count", () => {
    expect(resultSummary(0)).toBe("0 results")
    expect(resultSummary(1)).toBe("1 result")
    expect(resultSummary(12)).toBe("12 results")
  })
})
