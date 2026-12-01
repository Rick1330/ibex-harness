import { scopeOrder, type PaletteRow, type PaletteScopeId } from "@/lib/search-model"

/**
 * Ranking for the ⌘K palette (board 06).
 *
 * Rules, in order and applied to every term:
 *
 * 1. **Exact beats prefix beats substring beats detail.** A row whose label
 *    equals the term scores 4, a label (or a word in it) that starts with the
 *    term scores 3, a label that contains it scores 2, and a term found only in
 *    the mono detail or the id scores 1. A term found nowhere scores 0 and does
 *    not remove the row — the server may have matched a field the palette does
 *    not carry, and hiding that would be a lie about what was read.
 * 2. **Recency breaks a tie.** `recency` is an ISO timestamp; rows without one
 *    sort after rows with one, and two rows with the same instant keep label
 *    order.
 * 3. **Stable last resort**: label, then id, both compared case-insensitively,
 *    so the same input always renders the same order.
 *
 * Filtering is *not* done here: `search-sections.ts` applies the parsed query
 * through `createPredicate`. This module only orders and highlights. With no
 * terms at all, `rankRows` returns the rows untouched: the caller's order (the
 * navigation registry's) is the useful one at rest.
 */

const EXACT = 4
const PREFIX = 3
const SUBSTRING = 2
const DETAIL = 1

function words(value: string): string[] {
  return value.split(/[^\p{L}\p{N}]+/u).filter(Boolean)
}

export function scoreTerm(row: PaletteRow, term: string): number {
  const needle = term.toLowerCase()
  if (needle === "") return 0

  const label = row.label.toLowerCase()
  if (label === needle) return EXACT
  if (label.startsWith(needle)) return PREFIX
  if (words(label).some((word) => word.startsWith(needle))) return PREFIX
  if (label.includes(needle)) return SUBSTRING
  if (row.detail.toLowerCase().includes(needle)) return DETAIL
  if (row.id.toLowerCase().includes(needle)) return DETAIL
  return 0
}

export function scoreRow(row: PaletteRow, terms: string[]): number {
  return terms.reduce((total, term) => total + scoreTerm(row, term), 0)
}

function recencyOf(row: PaletteRow): number | null {
  if (!row.recency) return null
  const parsed = Date.parse(row.recency)
  return Number.isNaN(parsed) ? null : parsed
}

function compareText(left: string, right: string): number {
  const a = left.toLowerCase()
  const b = right.toLowerCase()
  if (a < b) return -1
  if (a > b) return 1
  return 0
}

export function compareRows(left: PaletteRow, right: PaletteRow, terms: string[]): number {
  const byScore = scoreRow(right, terms) - scoreRow(left, terms)
  if (byScore !== 0) return byScore

  const leftRecency = recencyOf(left)
  const rightRecency = recencyOf(right)
  if (leftRecency !== rightRecency) {
    if (leftRecency === null) return 1
    if (rightRecency === null) return -1
    return rightRecency - leftRecency
  }

  const byLabel = compareText(left.label, right.label)
  if (byLabel !== 0) return byLabel
  return compareText(left.id, right.id)
}

export function rankRows(rows: PaletteRow[], terms: string[]): PaletteRow[] {
  // No term means "show me what is there": the navigation registry's order is
  // the useful order for the page list, and re-sorting it alphabetically would
  // scatter the groups the sidebar keeps together.
  if (terms.length === 0) return [...rows]
  return [...rows].sort((left, right) => compareRows(left, right, terms))
}

export type PaletteGroup = {
  scope: PaletteScopeId
  rows: PaletteRow[]
}

/** Group ranked rows by scope, in the board's group order. */
export function groupByScope(rows: PaletteRow[]): PaletteGroup[] {
  const groups = new Map<PaletteScopeId, PaletteRow[]>()
  for (const row of rows) {
    const bucket = groups.get(row.scope)
    if (bucket) bucket.push(row)
    else groups.set(row.scope, [row])
  }
  return [...groups.entries()]
    .map(([scope, entries]) => ({ scope, rows: entries }))
    .sort((left, right) => scopeOrder(left.scope) - scopeOrder(right.scope))
}

export type HighlightSegment = { text: string; match: boolean }

/**
 * Split a label into plain and matched segments for the board's accent `<b>`
 * around the matched part. Longest term first, so `order` wins over `or`.
 */
export function highlight(text: string, terms: string[]): HighlightSegment[] {
  const needles = [...new Set(terms.filter(Boolean))].sort((left, right) => right.length - left.length)
  if (needles.length === 0) return [{ text, match: false }]

  const lower = text.toLowerCase()
  const segments: HighlightSegment[] = []
  let index = 0
  let cursor = 0

  while (index < text.length) {
    const hit = needles.find((needle) => lower.startsWith(needle.toLowerCase(), index))
    if (!hit) {
      index += 1
      continue
    }
    if (index > cursor) segments.push({ text: text.slice(cursor, index), match: false })
    segments.push({ text: text.slice(index, index + hit.length), match: true })
    index += hit.length
    cursor = index
  }

  if (cursor < text.length) segments.push({ text: text.slice(cursor), match: false })
  return segments.length > 0 ? segments : [{ text, match: false }]
}
