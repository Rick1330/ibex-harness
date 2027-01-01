/**
 * Pure helpers for the trace page's run-list triage after the runs table moved
 * to `IxDataTable`. Keeping selection arithmetic and target classification
 * here makes them testable without mounting the page.
 */
export type TriageRun = { id: string }

/** Next selected run id with wrap-around, matching the previous triage handler. */
export function nextTriageRunId<T extends TriageRun>(
  rows: readonly T[],
  selectedId: string | null,
  delta: number,
): string | null {
  if (rows.length === 0) return null
  const index = rows.findIndex((row) => row.id === selectedId)
  let next: number
  if (index < 0) {
    next = delta > 0 ? 0 : rows.length - 1
  } else {
    next = (index + delta + rows.length) % rows.length
  }
  return rows[next]?.id ?? null
}

/** True when focus is inside the shared `IxDataTable` root. */
export function focusInsideRunList(active: Element | null): boolean {
  return active !== null && active.closest(".ix-list-root") !== null
}

const RUN_LIST_INTERACTIVE = "a, button, input, select, textarea"

/**
 * The run key a delegated row click should open, or null when the target is a
 * nested control or outside a row. Element (not HTMLElement) keeps SVG/path
 * targets inside the Open chevron working.
 */
export function runIdFromClickTarget(target: EventTarget | null): string | null {
  if (!(target instanceof Element)) return null
  if (target.closest(RUN_LIST_INTERACTIVE)) return null
  return target.closest<HTMLElement>("[data-key]")?.dataset.key ?? null
}

export type TriageKeyIntent = "next" | "previous" | "open"

/** Shortcut intent, ignoring modified key chords. */
export function triageKeyIntent(
  event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey">,
): TriageKeyIntent | null {
  if (event.ctrlKey || event.metaKey || event.altKey) return null
  if (event.key === "j" || event.key === "J") return "next"
  if (event.key === "k" || event.key === "K") return "previous"
  if (event.key === "Enter") return "open"
  return null
}
