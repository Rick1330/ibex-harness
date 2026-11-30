/**
 * Design-state override for a preview surface.
 *
 * A preview surface resolves through `useSurfaceData` to its labelled fixture,
 * because the registry says it is not served. That is the honest normal state, and
 * it also means the error, refused and unavailable states a live surface would
 * render can never occur on their own. The design still specifies them (board 05),
 * so a preview page may be asked to render one explicitly with `?state=`.
 *
 * The override is presentation only:
 *
 * - it never changes the surface's availability, and it never makes a fixture look
 *   live — every overridden state carries a "State preview" chip;
 * - `fixture` is the default, so a normal visit is unaffected;
 * - an unknown value falls back to `fixture` rather than inventing a state.
 *
 * Kept pure and separate so all five platform-tier preview pages share one
 * vocabulary and one parser, and so the parser is unit-tested without a DOM.
 */

export const PREVIEW_STATES = [
  "fixture",
  "skeleton",
  "empty",
  "error",
  "unauthorized",
  "forbidden",
  "unavailable",
] as const

export type PreviewState = (typeof PREVIEW_STATES)[number]

export const PREVIEW_STATE_DEFAULT: PreviewState = "fixture"

export const PREVIEW_STATE_LABELS: Record<PreviewState, string> = {
  fixture: "Fixture",
  skeleton: "Loading",
  empty: "Empty",
  error: "Read failed",
  unauthorized: "Not signed in",
  forbidden: "Not permitted",
  unavailable: "Unavailable",
}

/** Why the page is showing this state, in the reader's words. */
export const PREVIEW_STATE_MEANING: Record<PreviewState, string> = {
  fixture: "The labelled fixture this surface renders while no contract is served.",
  skeleton: "Row-shaped placeholders while a read is still in flight.",
  empty: "The filters matched no row in the fixture.",
  error: "The read failed before returning a usable payload.",
  unauthorized: "No operator session, so the read is refused.",
  forbidden: "A session exists but lacks the grant the read needs.",
  unavailable: "The read did not resolve; nothing is substituted for the gap.",
}

export function isPreviewState(value: unknown): value is PreviewState {
  return typeof value === "string" && (PREVIEW_STATES as readonly string[]).includes(value)
}

/**
 * Reads the override from a route query value.
 *
 * An array (a repeated parameter) is not a state: it is dropped rather than
 * resolved to its first member, because picking one would silently choose.
 */
export function parsePreviewState(value: unknown): PreviewState {
  return isPreviewState(value) ? value : PREVIEW_STATE_DEFAULT
}

/** True when the page was asked to render something other than the fixture. */
export function isPreviewStateOverride(state: PreviewState): boolean {
  return state !== PREVIEW_STATE_DEFAULT
}
