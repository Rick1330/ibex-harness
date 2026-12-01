/**
 * The id shared by a Filters toggle and the panel it controls.
 *
 * `aria-controls` is a *reference*: a toggle that names a panel id which is not in
 * the document is an `aria-valid-attr-value` failure, and axe reports it as
 * critical. The relationship had already drifted once — both list bars hard-coded
 * `session-filters` / `memory-filters` while the agent tabs rendered
 * `agent-session-filters` / `agent-memory-filters`, so on `/agents/:id/sessions`
 * and `/agents/:id/memories` the toggle pointed at an id no element carried.
 *
 * The fix is to make one registry the only place a panel id is written down: the
 * panel renders it, the bar receives it as `panelId`, and the page hands the bar
 * the same constant the panel renders. `tests/filter-panels.test.ts` holds the
 * three ends together, so a new list cannot introduce a second literal.
 */
export const FILTER_PANEL_IDS = {
  /** The organization Sessions index (`/sessions`). */
  sessions: "session-filters",
  /** The organization Memories index (`/memories`). */
  memories: "memory-filters",
  /** The Sessions tab of an agent (`/agents/:id/sessions`). */
  agentSessions: "agent-session-filters",
  /** The Memories tab of an agent (`/agents/:id/memories`). */
  agentMemories: "agent-memory-filters",
} as const

export type FilterPanelKey = keyof typeof FILTER_PANEL_IDS

/** The id for a key. Used where a template needs the value, not the map. */
export function filterPanelId(key: FilterPanelKey): string {
  return FILTER_PANEL_IDS[key]
}
