/**
 * The URL checks the three indexes share.
 *
 * Sessions, memories and directives each own a request layer and a query layer
 * on the same address bar, and each refuses a hand-edited link it cannot
 * reproduce. The window, ordering and grouping rules are the same in all three,
 * and so is the sentence the reader is shown, so they live here once and each
 * index composes them in its own order.
 *
 * Every function returns a reader-facing reason or `null`. They are pure reads
 * of the parameters: nothing here parses the query language.
 */

/** `from` / `to` present but not a timestamp. */
export function timestampReason(params: URLSearchParams): string | null {
  for (const key of ["from", "to"]) {
    const value = params.get(key)
    if (value !== null && !Number.isFinite(Date.parse(value))) return `“${key}” is not a timestamp`
  }
  return null
}

/** Both bounds present and not increasing, so the window is empty. */
export function emptyRangeReason(params: URLSearchParams): string | null {
  const from = params.get("from")
  const to = params.get("to")
  if (from !== null && to !== null && Date.parse(from) >= Date.parse(to)) return "the range is empty"
  return null
}

/** `range` names neither a preset this page knows nor `custom`. */
export function rangePresetReason(params: URLSearchParams, presets: readonly string[]): string | null {
  const range = params.get("range")
  if (range !== null && range !== "custom" && !presets.includes(range)) return `unknown range “${range}”`
  return null
}

/** `group` is not one of the fields this index can group by. */
export function groupingReason(params: URLSearchParams, known: ReadonlySet<string>): string | null {
  const group = params.get("group")
  if (group !== null && !known.has(group)) return `unknown grouping “${group}”`
  return null
}

/** `sort` is not a field this index can sort by, with or without the `-` prefix. */
export function sortReason(params: URLSearchParams, known: ReadonlySet<string>): string | null {
  const sort = params.get("sort")
  if (sort !== null && !known.has(sort.replace(/^-/, ""))) return `unknown sort “${sort}”`
  return null
}
