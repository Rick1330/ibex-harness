/**
 * Shell state: the time range and the live tail.
 *
 * Pure functions and constants, so the header controls, the tests and the pages
 * share one definition. The state itself lives in `useConsoleChrome`.
 */

export type LiveTailState = "off" | "paused" | "live"

export const LIVE_TAIL_ORDER: LiveTailState[] = ["off", "live", "paused"]

/**
 * off -> live -> paused -> off.
 *
 * A single control has to be able to reach all three states; the accessible name
 * names both the current state and what the next press does, so the cycle is never
 * guessed from the dot.
 */
export function nextLiveTail(state: LiveTailState): LiveTailState {
  const index = LIVE_TAIL_ORDER.indexOf(state)
  return LIVE_TAIL_ORDER[(index + 1) % LIVE_TAIL_ORDER.length] ?? "off"
}

export type LiveTailView = {
  label: string
  ariaLabel: string
  tone: "neutral" | "ok" | "warn"
  pulse: boolean
}

export function liveTailView(state: LiveTailState, supported: boolean): LiveTailView {
  if (!supported) {
    return {
      label: "Live tail",
      ariaLabel: "Live tail: no stream connected on this surface",
      tone: "neutral",
      pulse: false,
    }
  }
  if (state === "live") {
    return { label: "Live tail", ariaLabel: "Live tail: live. Pause the tail.", tone: "ok", pulse: true }
  }
  if (state === "paused") {
    return { label: "Live tail paused", ariaLabel: "Live tail: paused. Stop the tail.", tone: "warn", pulse: false }
  }
  return { label: "Live tail off", ariaLabel: "Live tail: off. Start the tail.", tone: "neutral", pulse: false }
}

export type TimeRangePreset = {
  value: string
  label: string
}

/** Board 03: the presets, in the order the menu shows them. */
export const TIME_RANGE_PRESETS: TimeRangePreset[] = [
  { value: "15m", label: "Last 15 min" },
  { value: "1h", label: "Last 1 h" },
  { value: "24h", label: "Last 24 h" },
  { value: "7d", label: "Last 7 d" },
  { value: "30d", label: "Last 30 d" },
]

export const DEFAULT_TIME_RANGE = "24h"

export function timeRangeLabel(preset: string): string {
  return TIME_RANGE_PRESETS.find((candidate) => candidate.value === preset)?.label ?? preset
}

/** The chip text for the effective capture policy (spec §6). */
export function contentModeLabel(mode: "metadata_only" | "full_content", audited: boolean): string {
  if (mode === "full_content") return audited ? "Content: full, audited" : "Content: full"
  return "Content: metadata only"
}
