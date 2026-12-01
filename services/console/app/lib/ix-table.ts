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

type ClosestTarget = { closest?: (selector: string) => unknown }

/**
 * Whether the event landed on a control inside a row rather than on the row.
 *
 * The table listens on its container, so `keydown` from a nested link or button
 * bubbles to it. Treating that as a row key would `preventDefault()` the
 * control's own activation and open whichever row happened to be active — which,
 * after tabbing to a later row's button, is the row before it.
 */
export function isRowControlTarget(target: EventTarget | null): boolean {
  const element = target as ClosestTarget | null
  if (!element || typeof element.closest !== "function") return false
  return Boolean(element.closest(ROW_CONTROL_SELECTOR))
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
