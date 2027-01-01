/**
 * Browser-local display density for the Console.
 *
 * The preference is presentation only: it never leaves the browser and it is
 * not a settings write. The key and value vocabulary match the site Console
 * demo (`ibex-density` = `compact` | `comfortable`) so a preference carried
 * between the demo and the Console reads the same.
 */
export const DISPLAY_DENSITY_STORAGE_KEY = "ibex-density"

export type DisplayDensity = "compact" | "comfortable"

export const DEFAULT_DISPLAY_DENSITY: DisplayDensity = "comfortable"

/**
 * Parse a stored density value. Anything other than the exact `compact` token
 * — missing, corrupt, or a legacy value — falls back to `comfortable`.
 */
export function parseDisplayDensity(stored: string | null | undefined): DisplayDensity {
  return stored === "compact" ? "compact" : "comfortable"
}

/** The value written to storage for a checkbox state. */
export function displayDensityForCompact(compact: boolean): DisplayDensity {
  return compact ? "compact" : "comfortable"
}
