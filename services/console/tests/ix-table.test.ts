// @vitest-environment jsdom
import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { ref } from "vue"

import { cardShape, createRowSelection, isRowControlTarget, ROW_CONTROL_SELECTOR } from "../app/lib/ix-table"

/**
 * The list primitive's interaction model.
 *
 * `IxDataTable` is the console's only list, so a defect here lands on every page
 * that renders rows — the three below each shipped that way.
 */

describe("card shape", () => {
  const columns = [
    { key: "agent", header: "Agent" },
    { key: "live", header: "Live", mono: true },
    { key: "updated", header: "Updated" },
  ]

  it("renders the first column's slot instead of a value that does not exist", () => {
    // `DirectiveTable` and `McpToolsTable` declare columns with no `value`
    // accessor: the cell is entirely a slot. The card read `column.value`, so
    // directive cards lost the agent name and tool cards lost the tool name and
    // the button that opens it.
    const shape = cardShape(columns, undefined, ["cell-agent", "cell-live", "cell-updated"])
    expect(shape.title).toEqual({ key: "agent", slot: "cell-agent" })
    expect(shape.fields.map((entry) => entry.slot)).toEqual(["cell-live", "cell-updated"])
  })

  it("keeps the value path when the caller supplies no slot", () => {
    const shape = cardShape(columns, undefined, [])
    expect(shape.title).toEqual({ key: "agent", slot: "" })
    expect(shape.fields.every((entry) => entry.slot === "")).toBe(true)
  })

  it("leads with the titled column and drops it from the fields", () => {
    const shape = cardShape(columns, "live", ["cell-agent", "cell-live"])
    expect(shape.title).toEqual({ key: "live", slot: "cell-live" })
    expect(shape.fields.map((entry) => entry.column.key)).toEqual(["agent", "updated"])
  })

  it("has no title for a table with no columns", () => {
    expect(cardShape([], undefined, []).title).toEqual({ key: null, slot: "" })
  })
})

describe("nested row controls", () => {
  function row(inner: (cell: HTMLElement) => HTMLElement): { row: HTMLElement; target: HTMLElement } {
    const container = document.createElement("div")
    const rowElement = document.createElement("div")
    rowElement.setAttribute("role", "row")
    rowElement.setAttribute("data-key", "row-2")
    rowElement.tabIndex = 0
    const cell = document.createElement("div")
    rowElement.append(cell)
    container.append(rowElement)
    document.body.append(container)
    return { row: rowElement, target: inner(cell) }
  }

  it("leaves Enter on a button inside the row to that button", () => {
    const { target } = row((cell) => {
      const button = document.createElement("button")
      button.textContent = "Open"
      cell.append(button)
      return button
    })
    // The old handler treated this as a row key: `preventDefault()` fired the
    // button's action away and opened the previously active row instead.
    expect(isRowControlTarget(target)).toBe(true)
  })

  it("leaves Enter on a link, a form field and an ARIA control to the control", () => {
    for (const tag of ["a", "input", "select", "textarea"] as const) {
      const { target } = row((cell) => {
        const element = document.createElement(tag)
        cell.append(element)
        return element
      })
      expect(isRowControlTarget(target), tag).toBe(true)
    }
    for (const role of ["button", "link"]) {
      const { target } = row((cell) => {
        const element = document.createElement("span")
        element.setAttribute("role", role)
        cell.append(element)
        return element
      })
      expect(isRowControlTarget(target), role).toBe(true)
    }
    const { target: focusable } = row((cell) => {
      const element = document.createElement("span")
      element.tabIndex = 0
      cell.append(element)
      return element
    })
    expect(isRowControlTarget(focusable)).toBe(true)
  })

  it("keeps the row's own Enter, including its roving tabindex", () => {
    const { row: rowElement, target: cell } = row((cell) => cell)
    expect(isRowControlTarget(rowElement)).toBe(false)
    // A cell inside the row is the row for key handling: nothing nested owns Enter.
    expect(isRowControlTarget(cell)).toBe(false)
    expect(rowElement.getAttribute("data-key")).toBe("row-2")
  })

  it("names the row's tab stop as not-a-control", () => {
    expect(ROW_CONTROL_SELECTOR).toContain("[tabindex]:not([data-key])")
  })

  it("ignores a target that cannot hold controls", () => {
    expect(isRowControlTarget(null)).toBe(false)
    expect(isRowControlTarget({} as EventTarget)).toBe(false)
  })
})

describe("row selection", () => {
  const keys = ["a", "b", "c"]

  it("remembers the row the keyboard moved to when the caller binds no key", () => {
    // The session Timeline's turn table: `selectable` with no `selected-key`.
    // `activeIndex` used to be index 0 whenever `selected-key` was absent, so
    // repeated `ArrowDown` kept the second row focused and `Enter` opened the
    // first.
    const selection = createRowSelection({ keys: () => keys })
    expect(selection.activeIndex.value).toBe(0)
    selection.select(1)
    expect(selection.activeKey.value).toBe("b")
    expect(selection.activeIndex.value).toBe(1)
    selection.select(2)
    expect(selection.activeIndex.value).toBe(2)
  })

  it("reports every selection to a caller that controls the key", () => {
    const seen: Array<string | null> = []
    const selection = createRowSelection({
      keys: () => keys,
      selectedKey: () => "c",
      onSelect: (key) => seen.push(key),
    })
    expect(selection.activeIndex.value).toBe(2)
    selection.select(0)
    expect(seen).toEqual(["a"])
    // Controlled: the caller's value still decides the active row.
    expect(selection.activeKey.value).toBe("c")
    expect(selection.activeIndex.value).toBe(2)
  })

  it("treats a controlled null as a selection of nothing, not as no control", () => {
    const selection = createRowSelection({ keys: () => keys, selectedKey: () => null })
    selection.select(1)
    expect(selection.activeKey.value).toBeNull()
    expect(selection.activeIndex.value).toBe(0)
  })

  it("clears back to the first row", () => {
    const selection = createRowSelection({ keys: () => keys })
    selection.select(2)
    expect(selection.activeIndex.value).toBe(2)
    selection.clear()
    expect(selection.activeKey.value).toBeNull()
    expect(selection.activeIndex.value).toBe(0)
  })

  it("follows a changing row list", () => {
    const rows = ref(["a", "b", "c"])
    const selection = createRowSelection({ keys: () => rows.value })
    selection.select(2)
    rows.value = ["a", "b"]
    // The selected row is gone: the table falls back to the first row rather
    // than reporting an index the list no longer has.
    expect(selection.activeIndex.value).toBe(0)
  })

  it("has no active row when there are no rows", () => {
    const selection = createRowSelection({ keys: () => [] })
    expect(selection.activeIndex.value).toBe(-1)
    selection.select(0)
    expect(selection.activeKey.value).toBeNull()
  })
})

/**
 * The template half of the card fix. `cardShape` decides which slot a card
 * renders; this pins that the title really renders it, with the value kept only
 * as the fallback for a caller that supplies no slot.
 */
describe("the card renderer", () => {
  const source = readFileSync(
    path.join(import.meta.dirname, "../app/components/ix/IxDataTable.vue"),
    "utf8",
  )

  it("renders the title column's slot before falling back to the value", () => {
    const title = source.slice(source.indexOf('class="ix-card-title"'), source.indexOf('class="ix-card-fields"'))
    expect(title).toContain(':name="card.title.slot"')
    expect(title.indexOf(':name="card.title.slot"')).toBeLessThan(title.indexOf("titleValue(row) ?? "))
  })

  it("renders each field's slot when the caller supplied one", () => {
    const fields = source.slice(source.indexOf('class="ix-card-fields"'), source.indexOf('class="ix-card-empty"'))
    expect(fields).toContain(':name="entry.slot"')
    expect(fields.indexOf(':name="entry.slot"')).toBeLessThan(fields.indexOf("columnValue(entry.column, row) ?? "))
  })
})
