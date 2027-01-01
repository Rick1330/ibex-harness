import { describe, expect, it } from "vitest"

import {
  DEFAULT_DISPLAY_DENSITY,
  DISPLAY_DENSITY_STORAGE_KEY,
  displayDensityForCompact,
  parseDisplayDensity,
} from "../app/lib/display-density"

describe("display density", () => {
  it("uses the site demo's browser storage key and comfortable default", () => {
    expect(DISPLAY_DENSITY_STORAGE_KEY).toBe("ibex-density")
    expect(DEFAULT_DISPLAY_DENSITY).toBe("comfortable")
  })

  it("parses only the exact compact token as compact", () => {
    expect(parseDisplayDensity("compact")).toBe("compact")
    expect(parseDisplayDensity("comfortable")).toBe("comfortable")
    expect(parseDisplayDensity(null)).toBe("comfortable")
    expect(parseDisplayDensity(undefined)).toBe("comfortable")
    expect(parseDisplayDensity("")).toBe("comfortable")
    expect(parseDisplayDensity("Compact")).toBe("comfortable")
  })

  it("maps the checkbox state to the stored value", () => {
    expect(displayDensityForCompact(true)).toBe("compact")
    expect(displayDensityForCompact(false)).toBe("comfortable")
  })
})
