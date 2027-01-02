import { computed, ref } from "vue"
import type { ComputedRef } from "vue"

/**
 * The interaction model behind `IxDataTable`: which row is active, which shape a
 * card takes, and which key events belong to a control inside a row.
 *
 * Kept out of the component so it can be exercised without a DOM: the table is
 * the console's only list primitive, so a defect here is a defect on every page
 * that renders a list.
 */

/* ------------------------------------------------------------------ */
/* Selection                                                           */
/* ------------------------------------------------------------------ */

export type RowSelectionOptions = {
  /** The row keys, in render order. */
  keys: () => string[]
  /**
   * The key the caller controls, or `undefined` when it controls none. A
   * controlled `null` is not `undefined`: it is a caller saying "nothing is
   * selected", and it is not overridden by internal state.
   */
  selectedKey?: () => string | null | undefined
  /** Told about every selection, including the Escape clear (`null`). */
  onSelect?: (key: string | null) => void
}

export type RowSelection = {
  /** The key that is selected: the caller's when controlled, else this table's own. */
  activeKey: ComputedRef<string | null>
  /** The row the roving tabindex, `j`/`k`, `Enter` and `Esc` operate on. */
  activeIndex: ComputedRef<number>
  select: (index: number) => void
  clear: () => void
}

/**
 * The row selection, with an internal fallback when the caller supplies none.
 *
 * Without the fallback the active row is always index 0 whenever the caller does
 * not bind `selected-key`: `j`/`k` and the arrow keys move the focus ring, but
 * the next `Enter` re-opens the first row. The turn table on the session Timeline
 * is exactly that case — it enables selection for the keyboard moves and never
 * bound a key — so the table has to remember the row it moved to.
 *
 * A caller that binds `selected-key` keeps full control: the internal key is
 * still recorded (so unbinding starts from the last row, not the first) but it
 * never overrides the caller's value.
 */
export function createRowSelection(options: RowSelectionOptions): RowSelection {
  const internalKey = ref<string | null>(null)
  const controlled = options.selectedKey

  const activeKey = computed<string | null>(() => {
    const key = controlled?.()
    return key === undefined ? internalKey.value : key
  })

  const activeIndex = computed(() => {
    const keys = options.keys()
    const key = activeKey.value
    const index = key === null ? -1 : keys.indexOf(key)
    if (index !== -1) return index
    return keys.length > 0 ? 0 : -1
  })

  function assign(key: string | null): void {
    internalKey.value = key
    options.onSelect?.(key)
  }

  return {
    activeKey,
    activeIndex,
    select(index: number): void {
      const key = options.keys()[index]
      if (key !== undefined) assign(key)
    },
    clear(): void {
      assign(null)
    },
  }
}

/* ------------------------------------------------------------------ */
/* Keyboard ownership                                                  */
/* ------------------------------------------------------------------ */

/**
 * A control nested inside a row: it owns its own activation keys.
 *
 * `[tabindex]` is qualified with `:not([data-key])` because the row itself is a
 * tab stop (the roving tabindex) — the selector must describe what is *inside*
 * the row, or `Enter` on the row would be ignored along with `Enter` on a
 * button.
 */
export const ROW_CONTROL_SELECTOR = [
  "a",
  "button",
  "input",
  "select",
  "textarea",
  "[role='button']",
  "[role='link']",
  "[tabindex]:not([data-key])",
].join(", ")

type ClosestTarget = {
  closest?: (selector: string) => unknown
  contains?: (other: unknown) => boolean
}

/**
 * Whether the event landed on a control inside a row rather than on the row.
 *
 * The table listens on its container, so `keydown` from a nested link or button
 * bubbles to it. Treating that as a row key would `preventDefault()` the
 * control's own activation and open whichever row happened to be active — which,
 * after tabbing to a later row's button, is the row before it.
 *
 * The matched control must be nested *inside* the row: the focusable `<table>`
 * scroll stop is an ancestor of every row and matches the generic `[tabindex]`
 * clause, so without the row containment check it would swallow every row key
 * in the table shape.
 */
export function isRowControlTarget(target: EventTarget | null): boolean {
  const element = target as ClosestTarget | null
  if (!element || typeof element.closest !== "function") return false
  const control = element.closest(ROW_CONTROL_SELECTOR) as ClosestTarget | null
  if (!control) return false
  const row = element.closest("[data-key], [role='row']") as ClosestTarget | null
  if (row && typeof control.contains === "function" && control.contains(row)) return false
  return true
}

/**
 * The row index a key event's target is inside, read from the row's `data-key`.
 *
 * Escape clears the selection, and the selection's `activeIndex` then falls back
 * to the first row — but DOM focus stays on the row the reader was on. Row keys
 * must keep acting on the focused row (Space/Enter and j/k), not the fallback,
 * so the grid resolves the current index from the event target first and only
 * falls back to the selected row when focus is not inside a row (for example
 * the table scroll stop).
 */
export function focusedRowIndex(target: EventTarget | null, keys: readonly string[]): number | null {
  const element = target as ClosestTarget | null
  if (!element || typeof element.closest !== "function") return null
  const row = element.closest("[data-key]") as { dataset?: { key?: string } } | null | undefined
  const key = row?.dataset?.key ?? null
  if (key === null) return null
  const index = keys.indexOf(key)
  return index === -1 ? null : index
}

/* ------------------------------------------------------------------ */
/* Keyboard planning                                                   */
/* ------------------------------------------------------------------ */

export type GridKeyIntent = "next" | "previous" | "open" | "escape" | "select"

/**
 * The row-level intent for a key event, ignoring modified chords. Space selects
 * the focused row (the old row markup used `@keydown.space.prevent.stop` for the
 * Agents preview); the control guard still leaves Space on nested controls alone.
 */
export function gridKeyIntent(
  event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey">,
): GridKeyIntent | null {
  if (event.ctrlKey || event.metaKey || event.altKey) return null
  switch (event.key) {
    case "j":
    case "J":
    case "ArrowDown":
      return "next"
    case "k":
    case "K":
    case "ArrowUp":
      return "previous"
    case "Enter":
      return "open"
    case "Escape":
      return "escape"
    case " ":
    case "Spacebar":
      return "select"
    default:
      return null
  }
}

export type GridStep = { index: number; handled: boolean }

/**
 * The next row index for a j/k move.
 *
 * `wrap` keeps the trace-triage wrap behaviour; otherwise movement clamps at the
 * group edge. With `yieldAtEnds`, a clamped move that cannot change the index is
 * reported as not handled so the caller can pass the key to a page-level handler
 * (Explore's flattened list spans more than one per-group grid).
 */
export function nextGridIndex(options: {
  current: number
  count: number
  delta: number
  wrap: boolean
  yieldAtEnds?: boolean
}): GridStep {
  const { current, count, delta, wrap } = options
  if (count <= 0) return { index: current, handled: false }
  if (wrap) return { index: (current + delta + count) % count, handled: true }
  const next = Math.max(0, Math.min(current + delta, count - 1))
  if (next === current && options.yieldAtEnds) return { index: current, handled: false }
  return { index: next, handled: true }
}

export type GridKeyPlan =
  | { action: "none" }
  | { action: "move"; index: number }
  | { action: "select"; rowIndex: number }
  | { action: "open"; rowIndex: number }
  | { action: "escape" }

/**
 * Decide what a keydown inside an `IxDataTable` root does. `action: "none"` must
 * not `preventDefault()`: the event can still belong to a page shortcut or to a
 * control inside the row.
 */
export function planGridKey(options: {
  event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey">
  target: EventTarget | null
  selectable: boolean
  typingTarget: boolean
  currentIndex: number
  count: number
  wrapNavigation: boolean
  yieldAtEnds: boolean
}): GridKeyPlan {
  if (!options.selectable || options.typingTarget) return { action: "none" }
  const intent = gridKeyIntent(options.event)
  if (intent === null) return { action: "none" }
  if (isRowControlTarget(options.target)) return { action: "none" }
  if (intent === "escape") return { action: "escape" }
  if (intent === "select") {
    if (options.count <= 0) return { action: "none" }
    return { action: "select", rowIndex: Math.max(0, options.currentIndex) }
  }
  if (intent === "open") {
    if (options.currentIndex < 0 || options.currentIndex >= options.count) return { action: "none" }
    return { action: "open", rowIndex: options.currentIndex }
  }
  const step = nextGridIndex({
    current: Math.max(0, options.currentIndex),
    count: options.count,
    delta: intent === "next" ? 1 : -1,
    wrap: options.wrapNavigation,
    yieldAtEnds: options.yieldAtEnds,
  })
  if (!step.handled) return { action: "none" }
  return { action: "move", index: step.index }
}

/**
 * A column width the browser can use in a fixed-layout table. `auto` and `1fr`
 * are layout hints, not lengths: `1fr` is not valid CSS on `<col>`, and `auto`
 * must stay an automatically sized column.
 */
export function cssColumnWidth(width: string | undefined): string | undefined {
  if (!width) return undefined
  const value = width.trim()
  if (value === "" || value === "auto" || /fr$/i.test(value)) return undefined
  return value
}

/**
 * The minimum width for a fixed-layout table.
 *
 * In fixed layout an undeclared `<col>` gets whatever remains after the declared
 * columns. When the declared widths already meet or exceed the container that
 * remainder is 0, so an undeclared column (for example `Composite score` in the
 * run recall table) is evicted while its cell clips overflow. Give every
 * undeclared column a floor and turn the sum into a CSS `min-width`; the table
 * then scrolls inside its own region instead of collapsing a flexible column.
 */
export function minimumTableWidth(
  columns: readonly { width?: string }[],
  options: { minWidth?: string; flexibleMinWidth?: string } = {},
): string | undefined {
  const declared = columns
    .map((column) => cssColumnWidth(column.width))
    .filter((value): value is string => Boolean(value))
  const flexibleCount = columns.length - declared.length
  if (declared.length === 0 || flexibleCount === 0) return options.minWidth
  const flexibleMin = options.flexibleMinWidth ?? "10rem"
  const parts = [...declared, ...Array.from({ length: flexibleCount }, () => flexibleMin)]
  const minimum = parts.length === 1 ? parts[0]! : `calc(${parts.join(" + ")})`
  return options.minWidth ? `max(${options.minWidth}, ${minimum})` : minimum
}

/**
 * The row id a page-level flattened move should start from.
 *
 * Escape clears the selection, and the selection's derived id then falls back
 * to the first row — but DOM focus stays on the row the reader was on. The
 * per-group grids yield at a group edge so the page's flattened move runs;
 * starting it from the fallback selection would jump back to the top of the
 * list instead of crossing the edge from the focused row. Resolve the focused
 * row's `data-key` when focus is inside `IxDataTable` (the list root), and fall
 * back to the selected id when focus is outside the list or on the table scroll
 * stop (inside the list but not inside a row).
 */
function defaultActiveElement(): Element | null {
  return typeof document === "undefined" ? null : document.activeElement
}

export function currentListRowId(
  selectedId: string | null,
  options: { listSelector?: string; activeElement?: Element | null } = {},
): string | null {
  const active = options.activeElement ?? defaultActiveElement()
  if (!active || typeof active.closest !== "function") return selectedId
  const list = active.closest(options.listSelector ?? ".ix-list-root") as ClosestTarget | null
  if (!list) return selectedId
  const row = active.closest("[data-key]") as
    | { dataset?: { key?: string }; contains?: (other: unknown) => boolean }
    | null
    | undefined
  const key = row?.dataset?.key
  if (typeof key !== "string" || key === "") return selectedId
  // A row enclosing the list is not the list's row; guard against that shape.
  if (row && typeof list.contains === "function" && !list.contains(row)) return selectedId
  return key
}

/**
 * The next row id in a flattened list that spans more than one per-group grid.
 * Returns null when there are no rows. An absent selection starts from the
 * first row, and movement clamps at the list ends; a per-group grid yields at a
 * group edge so this page-level move can cross into the next group.
 */
export function nextFlatRowId<T extends { id: string }>(
  rows: readonly T[],
  selectedId: string | null,
  delta: number,
): string | null {
  if (rows.length === 0) return null
  const index = rows.findIndex((row) => row.id === selectedId)
  const next = Math.min(rows.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta))
  return rows[next]!.id
}

/* ------------------------------------------------------------------ */
/* Card shape                                                          */
/* ------------------------------------------------------------------ */

export type CardColumn = {
  key: string
  header?: string
  mono?: boolean
}

export type CardEntry<T> = {
  /** The column the cell renders, with its accessor and flags. */
  column: T
  /** The caller's `cell-<key>` slot, or "" when it supplied none. */
  slot: string
}

export type CardTitle = {
  /** The title column's key, or null when the table has no columns. */
  key: string | null
  /** The caller's `cell-<key>` slot for the title, or "". */
  slot: string
}

export type CardShape<T> = {
  title: CardTitle
  fields: Array<CardEntry<T>>
}

/**
 * The card shape below the compact threshold (board 94).
 *
 * The card leads with the title column and turns the rest into `label: value`
 * pairs. Each slot is named once here so the card renders the caller's cell the
 * same way the table does: a caller that supplies only slots — `DirectiveTable`,
 * `McpToolsTable` — has no `column.value` to fall back to, and a card that reads
 * the missing accessor loses the row's name and its controls.
 */
export function cardShape<T extends CardColumn>(
  columns: readonly T[],
  titleKey: string | undefined,
  slotNames: readonly string[],
): CardShape<T> {
  const title = columns.find((column) => column.key === titleKey) ?? columns[0]
  const slotFor = (key: string): string => {
    const slot = `cell-${key}`
    return slotNames.includes(slot) ? slot : ""
  }
  return {
    title: title ? { key: title.key, slot: slotFor(title.key) } : { key: null, slot: "" },
    fields: columns
      .filter((column) => column.key !== title?.key)
      .map((column) => ({ column, slot: slotFor(column.key) })),
  }
}
