// @vitest-environment jsdom
import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { ref } from "vue"

import {
  cardShape,
  createRowSelection,
  cssColumnWidth,
  currentListRowId,
  focusedRowIndex,
  gridKeyIntent,
  isRowControlTarget,
  minimumTableWidth,
  nextFlatRowId,
  nextGridIndex,
  planGridKey,
  ROW_CONTROL_SELECTOR,
} from "../app/lib/ix-table"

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

  it("does not treat the table's own scroll tab stop as a row control", () => {
    const table = document.createElement("table")
    table.tabIndex = 0
    const rowElement = document.createElement("tr")
    rowElement.setAttribute("data-key", "row-2")
    rowElement.tabIndex = 0
    const cell = document.createElement("td")
    rowElement.append(cell)
    table.append(rowElement)
    document.body.append(table)
    expect(isRowControlTarget(rowElement)).toBe(false)
    expect(isRowControlTarget(cell)).toBe(false)
  })

  it("treats descendants of links/buttons/ARIA controls as the control (pointer and key guard)", () => {
    const { target } = row((cell) => {
      const button = document.createElement("button")
      const icon = document.createElement("span")
      button.append(icon)
      cell.append(button)
      return icon
    })
    expect(isRowControlTarget(target)).toBe(true)
    const { target: linkChild } = row((cell) => {
      const link = document.createElement("a")
      const inner = document.createElement("span")
      link.append(inner)
      cell.append(link)
      return inner
    })
    expect(isRowControlTarget(linkChild)).toBe(true)
    const { target: roleChild } = row((cell) => {
      const control = document.createElement("span")
      control.setAttribute("role", "button")
      const inner = document.createElement("span")
      control.append(inner)
      cell.append(control)
      return inner
    })
    expect(isRowControlTarget(roleChild)).toBe(true)
  })

  it("allows selection on plain cells inside the row", () => {
    const { target } = row((cell) => cell)
    expect(isRowControlTarget(target)).toBe(false)
  })

  it("names the row's tab stop as not-a-control", () => {
    expect(ROW_CONTROL_SELECTOR).toContain("[tabindex]:not([data-key])")
  })

  it("ignores a target that cannot hold controls", () => {
    expect(isRowControlTarget(null)).toBe(false)
    expect(isRowControlTarget({} as EventTarget)).toBe(false)
  })
})

describe("grid keyboard planning", () => {
  const keyEvent = (key: string, init: Partial<KeyboardEvent> = {}) => ({
    key,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    ...init,
  })

  function rowTarget(inner?: (cell: HTMLElement) => HTMLElement): { row: HTMLElement; target: HTMLElement } {
    const rowElement = document.createElement("tr")
    rowElement.setAttribute("data-key", "row-1")
    rowElement.tabIndex = 0
    const cell = document.createElement("td")
    rowElement.append(cell)
    document.body.append(rowElement)
    return { row: rowElement, target: inner ? inner(cell) : cell }
  }

  const base = {
    event: keyEvent("j"),
    target: null as EventTarget | null,
    selectable: true,
    typingTarget: false,
    currentIndex: 0,
    count: 3,
    wrapNavigation: false,
    yieldAtEnds: false,
  }

  it("maps Space to select on a focused cell but leaves Space on a control alone", () => {
    const cell = rowTarget().target
    expect(planGridKey({ ...base, event: keyEvent(" "), target: cell })).toEqual({
      action: "select",
      rowIndex: 0,
    })
    expect(planGridKey({ ...base, event: keyEvent("Spacebar"), target: cell })).toEqual({
      action: "select",
      rowIndex: 0,
    })
    for (const tag of ["a", "button", "input", "select", "textarea"] as const) {
      const target = rowTarget((cellElement) => {
        const control = document.createElement(tag)
        cellElement.append(control)
        return control
      }).target
      expect(planGridKey({ ...base, event: keyEvent(" "), target }), tag).toEqual({ action: "none" })
    }
    const roleButton = rowTarget((cellElement) => {
      const control = document.createElement("span")
      control.setAttribute("role", "button")
      const inner = document.createElement("span")
      control.append(inner)
      cellElement.append(control)
      return inner
    }).target
    expect(planGridKey({ ...base, event: keyEvent(" "), target: roleButton })).toEqual({ action: "none" })
  })

  it("does not select a row while a typing target has focus", () => {
    const input = document.createElement("input")
    document.body.append(input)
    expect(
      planGridKey({ ...base, event: keyEvent(" "), target: input, typingTarget: true }),
    ).toEqual({ action: "none" })
  })

  it("yields at clamped edges when the page spans multiple grids, and clamps otherwise", () => {
    expect(
      nextGridIndex({ current: 2, count: 3, delta: 1, wrap: false, yieldAtEnds: true }),
    ).toEqual({ index: 2, handled: false })
    expect(
      nextGridIndex({ current: 0, count: 3, delta: -1, wrap: false, yieldAtEnds: true }),
    ).toEqual({ index: 0, handled: false })
    expect(
      nextGridIndex({ current: 2, count: 3, delta: 1, wrap: false, yieldAtEnds: false }),
    ).toEqual({ index: 2, handled: true })
    expect(nextGridIndex({ current: 2, count: 3, delta: 1, wrap: true })).toEqual({
      index: 0,
      handled: true,
    })
    const cell = rowTarget().target
    expect(
      planGridKey({ ...base, event: keyEvent("j"), target: cell, currentIndex: 2, yieldAtEnds: true }),
    ).toEqual({ action: "none" })
    expect(
      planGridKey({ ...base, event: keyEvent("j"), target: cell, currentIndex: 1, yieldAtEnds: true }),
    ).toEqual({ action: "move", index: 2 })
  })

  it("ignores the table scroll stop so the page handler can catch the key", () => {
    const table = document.createElement("table")
    table.tabIndex = 0
    document.body.append(table)
    for (const key of ["j", "k", "Enter", " "]) {
      expect(planGridKey({ ...base, event: keyEvent(key), target: table }), key).toEqual({
        action: "none",
      })
    }
  })

  it("leaves modified chords to the browser/page", () => {
    expect(gridKeyIntent(keyEvent("j", { metaKey: true }))).toBeNull()
    expect(gridKeyIntent(keyEvent(" ", { ctrlKey: true }))).toBeNull()
    expect(gridKeyIntent(keyEvent("Enter"))).toBe("open")
    expect(gridKeyIntent(keyEvent("Escape"))).toBe("escape")
  })
})

describe("focused row after Escape", () => {
  const keys = ["row-1", "row-2", "row-3"]
  const keyEvent = (key: string) => ({ key, ctrlKey: false, metaKey: false, altKey: false })

  function rowElement(key: string): { row: HTMLElement; cell: HTMLElement } {
    const row = document.createElement("tr")
    row.setAttribute("data-key", key)
    row.tabIndex = 0
    const cell = document.createElement("td")
    row.append(cell)
    document.body.append(row)
    return { row, cell }
  }

  it("reads the row index from the event target's enclosing data-key", () => {
    const { row, cell } = rowElement("row-2")
    expect(focusedRowIndex(row, keys)).toBe(1)
    expect(focusedRowIndex(cell, keys)).toBe(1)
    expect(focusedRowIndex(rowElement("missing").cell, keys)).toBeNull()
    const table = document.createElement("table")
    table.tabIndex = 0
    expect(focusedRowIndex(table, keys)).toBeNull()
    expect(focusedRowIndex(null, keys)).toBeNull()
    expect(focusedRowIndex({} as EventTarget, keys)).toBeNull()
  })

  it("keeps Space, Enter and j/k on the focused row after Escape clears the selection", () => {
    const selection = createRowSelection({ keys: () => keys })
    selection.select(1)
    selection.clear()
    // Selection itself still falls back to the first row on clear.
    expect(selection.activeIndex.value).toBe(0)

    const { cell } = rowElement("row-2")
    const current = focusedRowIndex(cell, keys)
    expect(current).toBe(1)
    const base = {
      target: cell,
      selectable: true,
      typingTarget: false,
      currentIndex: current!,
      count: keys.length,
      wrapNavigation: false,
      yieldAtEnds: false,
    }
    expect(planGridKey({ ...base, event: keyEvent(" ") })).toEqual({ action: "select", rowIndex: 1 })
    expect(planGridKey({ ...base, event: keyEvent("Enter") })).toEqual({ action: "open", rowIndex: 1 })
    expect(planGridKey({ ...base, event: keyEvent("j") })).toEqual({ action: "move", index: 2 })
    expect(planGridKey({ ...base, event: keyEvent("k") })).toEqual({ action: "move", index: 0 })
  })
})

describe("column widths", () => {
  it("treats only real CSS lengths as declared widths", () => {
    expect(cssColumnWidth("150px")).toBe("150px")
    expect(cssColumnWidth("7.5rem")).toBe("7.5rem")
    expect(cssColumnWidth("auto")).toBeUndefined()
    expect(cssColumnWidth("1fr")).toBeUndefined()
    expect(cssColumnWidth(undefined)).toBeUndefined()
    expect(cssColumnWidth(" ")).toBeUndefined()
  })

  it("gives undeclared fixed-layout columns a minimum share so none is evicted", () => {
    // RunRecallPanel: seven declared widths sum to 41rem and `Composite score`
    // is undeclared. At 1280 the recall track is narrower than the declared
    // widths, so in fixed layout the undeclared column collapsed to 0.
    const columns = [
      { width: "4rem" },
      { width: "4rem" },
      { width: "7rem" },
      { width: "7.5rem" },
      {},
      { width: "5rem" },
      { width: "7rem" },
      { width: "8rem" },
    ]
    expect(minimumTableWidth(columns)).toBe(
      "calc(4rem + 4rem + 7rem + 7.5rem + 5rem + 7rem + 8rem + 10rem)",
    )
    expect(minimumTableWidth(columns, { minWidth: "74rem" })).toBe(
      "max(74rem, calc(4rem + 4rem + 7rem + 7.5rem + 5rem + 7rem + 8rem + 10rem))",
    )
    expect(minimumTableWidth(columns, { flexibleMinWidth: "6rem" })).toContain("+ 6rem)")
  })

  it("keeps a caller's min-width when every column is declared or none is", () => {
    expect(minimumTableWidth([{ width: "4rem" }, { width: "8rem" }])).toBeUndefined()
    expect(minimumTableWidth([{ width: "4rem" }, { width: "8rem" }], { minWidth: "20rem" })).toBe("20rem")
    expect(minimumTableWidth([{}, {}], { minWidth: "30rem" })).toBe("30rem")
    expect(minimumTableWidth([{}, {}])).toBeUndefined()
  })
})

describe("focused row for the page-level flattened move", () => {
  function mountList(): { list: HTMLElement; rows: HTMLElement[] } {
    const list = document.createElement("div")
    list.className = "ix-list-root"
    const rows = ["a-1", "a-2"].map((key) => {
      const row = document.createElement("tr")
      row.setAttribute("data-key", key)
      row.tabIndex = 0
      const cell = document.createElement("td")
      row.append(cell)
      list.append(row)
      return row
    })
    document.body.append(list)
    return { list, rows }
  }

  it("prefers the focused row over the selection fallback after Escape", () => {
    const { list, rows } = mountList()
    rows[1]!.focus()
    expect(document.activeElement).toBe(rows[1])
    expect(currentListRowId("a-1")).toBe("a-2")
    rows[1]!.blur()
    list.remove()
  })

  it("falls back to the selected id when no row has focus", () => {
    const { list } = mountList()
    ;(document.activeElement as HTMLElement | null)?.blur()
    expect(currentListRowId("a-1")).toBe("a-1")
    list.remove()
  })

  it("falls back when the focused element is outside the list", () => {
    const { list } = mountList()
    const outside = document.createElement("button")
    document.body.append(outside)
    outside.focus()
    expect(document.activeElement).toBe(outside)
    expect(currentListRowId("a-1")).toBe("a-1")
    outside.remove()
    list.remove()
  })

  it("falls back on the table scroll stop inside the list but outside a row", () => {
    const { list } = mountList()
    const table = document.createElement("table")
    table.tabIndex = 0
    list.append(table)
    table.focus()
    expect(currentListRowId("a-1")).toBe("a-1")
    table.remove()
    list.remove()
  })
})

describe("flattened list navigation", () => {
  const groups = [
    { rows: [{ id: "a-1" }] },
    { rows: [{ id: "b-1" }, { id: "b-2" }] },
  ]
  const shown = groups.flatMap((group) => group.rows)

  it("crosses a group boundary when the per-group grid yielded at its end", () => {
    expect(nextFlatRowId(shown, "a-1", 1)).toBe("b-1")
    expect(nextFlatRowId(shown, "b-1", -1)).toBe("a-1")
    expect(nextFlatRowId(shown, "b-1", 1)).toBe("b-2")
  })

  it("clamps at the flattened list ends and starts from the first row when none is selected", () => {
    expect(nextFlatRowId(shown, "b-2", 1)).toBe("b-2")
    expect(nextFlatRowId(shown, "a-1", -1)).toBe("a-1")
    expect(nextFlatRowId(shown, null, 1)).toBe("b-1")
    expect(nextFlatRowId([], null, 1)).toBeNull()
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

  it("guards row click and double-click with the nested-control check", () => {
    expect(source).toContain('@click="onRowClick(index, $event)"')
    expect(source).toContain('@dblclick="onRowDoubleClick(row, $event)"')
    const clickHandler = source.slice(source.indexOf("function onRowClick"), source.indexOf("function onRowDoubleClick"))
    expect(clickHandler).toContain("isRowControlTarget(event.target)")
    const doubleClickHandler = source.slice(
      source.indexOf("function onRowDoubleClick"),
      source.indexOf("function columnWidth"),
    )
    expect(doubleClickHandler).toContain("isRowControlTarget(event.target)")
  })

  it("uses fixed layout for tables with declared column widths", () => {
    expect(source).toContain("'ix-data-table--fixed': fixedLayout")
    expect(source).toContain("table-layout: fixed")
    expect(source).toContain("minimumTableWidth(props.columns")
    expect(source).toContain(':style="tableMinWidth ? { minWidth: tableMinWidth } : undefined"')
  })

  it("keeps decorative skeleton rows out of the accessibility tree and rowcount", () => {
    expect(source).toContain(':aria-hidden="decorativeRows ? \'true\' : undefined"')
    expect(source).toContain(':aria-rowcount="decorativeRows ? undefined : rows.length"')
    expect(source).toContain("decorativeRows: false")
  })
})
