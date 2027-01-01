import { computed } from "vue"

import {
  DEFAULT_DISPLAY_DENSITY,
  DISPLAY_DENSITY_STORAGE_KEY,
  displayDensityForCompact,
  parseDisplayDensity,
  type DisplayDensity,
} from "@/lib/display-density"

/**
 * Compact display: a browser-local density preference (no server write).
 *
 * The initial state is `comfortable` on both server and first client render so
 * hydration matches; `hydrateCompactDisplay()` runs on the default layout's
 * mount, reads localStorage, and applies or removes `compact` on
 * `document.documentElement`. Toggling writes the same key the site demo uses
 * (`ibex-density`) and applies the class immediately, so the preference holds
 * across pages and reloads without touching the operator API.
 *
 * On a route whose surface is read-only (every Settings data route), this
 * changes only local presentation; the data boundary is unchanged.
 */
export function useCompactDisplay() {
  const density = useState<DisplayDensity>("console.display.density", () => DEFAULT_DISPLAY_DENSITY)

  const compact = computed(() => density.value === "compact")

  function applyDensityClass(value: DisplayDensity): void {
    if (!import.meta.client) return
    document.documentElement.classList.toggle("compact", value === "compact")
  }

  function persistDensity(value: DisplayDensity): void {
    if (!import.meta.client) return
    try {
      window.localStorage.setItem(DISPLAY_DENSITY_STORAGE_KEY, value)
    } catch {
      // A blocked or full store still applies the preference for this page view.
    }
  }

  function setDensity(value: DisplayDensity): void {
    density.value = value
    applyDensityClass(value)
    persistDensity(value)
  }

  function setCompact(value: boolean): void {
    setDensity(displayDensityForCompact(value))
  }

  function toggleCompact(): void {
    setCompact(!compact.value)
  }

  /** Read the browser-stored preference and apply it. Call on layout mount. */
  function hydrateCompactDisplay(): void {
    if (!import.meta.client) return
    let stored: string | null = null
    try {
      stored = window.localStorage.getItem(DISPLAY_DENSITY_STORAGE_KEY)
    } catch {
      // Blocked storage keeps the default (comfortable).
    }
    const next = parseDisplayDensity(stored)
    density.value = next
    applyDensityClass(next)
  }

  return {
    compact,
    density: computed(() => density.value),
    setDensity,
    setCompact,
    toggleCompact,
    hydrateCompactDisplay,
  }
}
