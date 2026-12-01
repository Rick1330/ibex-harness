import type { PaletteScopeFilter } from "@/lib/search-model"

/**
 * The palette's interaction state, as a pure reducer.
 *
 * Open / close / move / select is logic, not DOM: the component dispatches and
 * renders, the tests call the reducer directly with no browser. `count` is the
 * number of navigable rows, passed in so the reducer never has to know what a
 * row is.
 */

export type PaletteState = {
  open: boolean
  query: string
  /** Index into the navigable row list. `0` when the list is empty. */
  activeIndex: number
  filter: PaletteScopeFilter
}

export type PaletteAction =
  | { type: "open" }
  | { type: "close" }
  | { type: "toggle" }
  | { type: "query"; value: string }
  | { type: "filter"; scope: PaletteScopeFilter }
  | { type: "move"; delta: number }
  | { type: "activate"; index: number }

export const INITIAL_PALETTE_STATE: PaletteState = {
  open: false,
  query: "",
  activeIndex: 0,
  filter: "all",
}

/** Wrap around both ends, and stay at 0 when there is nothing to move through. */
export function moveIndex(index: number, delta: number, count: number): number {
  if (count <= 0) return 0
  return (index + delta + count) % count
}

/** An index that exists for `count` rows; a shrinking list clamps to its end. */
export function clampIndex(index: number, count: number): number {
  if (count <= 0) return 0
  return Math.min(Math.max(index, 0), count - 1)
}

export function reducePalette(state: PaletteState, action: PaletteAction, count = 0): PaletteState {
  switch (action.type) {
    case "open":
      return { ...state, open: true, query: "", activeIndex: 0, filter: "all" }
    case "close":
      return { ...INITIAL_PALETTE_STATE }
    case "toggle":
      return state.open ? { ...INITIAL_PALETTE_STATE } : { ...state, open: true, query: "", activeIndex: 0, filter: "all" }
    case "query":
      return { ...state, query: action.value, activeIndex: 0 }
    case "filter":
      return { ...state, filter: action.scope, activeIndex: 0 }
    case "move":
      return { ...state, activeIndex: moveIndex(state.activeIndex, action.delta, count) }
    case "activate":
      return { ...state, activeIndex: clampIndex(action.index, count) }
    default:
      return state
  }
}

/** The id of the active row, or `null` when there is nothing to point at. */
export function activeOptionId(rows: Array<{ id: string }>, index: number): string | null {
  if (rows.length === 0) return null
  const row = rows[clampIndex(index, rows.length)]
  return row ? optionElementId(row.id) : null
}

/** `pages:sessions` → `ix-palette-option-pages-sessions`: a valid HTML id. */
export function optionElementId(rowId: string): string {
  return `ix-palette-option-${rowId.replace(/[^a-zA-Z0-9_-]/g, "-")}`
}

/** The result count as the live region reads it. */
export function resultSummary(count: number): string {
  return count === 1 ? "1 result" : `${count} results`
}
