import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { IX_BREAKPOINTS, resolveTier, type IxTier } from "@/composables/useBreakpoint"

/**
 * Board 94 publishes four widths. They are written twice — once as Tailwind
 * `--breakpoint-*` keys in `main.css`, once in `useBreakpoint.ts` for the
 * decisions that must happen in script — and this test is what stops the two
 * copies drifting apart.
 */
const CSS = readFileSync(path.resolve(import.meta.dirname, "../app/assets/css/main.css"), "utf8")

function cssBreakpoints(): Record<string, number> {
  const found: Record<string, number> = {}
  for (const match of CSS.matchAll(/--breakpoint-([a-z]+):\s*(\d+)px;/g)) {
    found[match[1]!] = Number(match[2])
  }
  return found
}

describe("responsive breakpoints", () => {
  it("declares the four thresholds in CSS exactly once each", () => {
    expect(cssBreakpoints()).toEqual({
      phone: 640,
      tablet: 834,
      compact: 1280,
      laptop: 1440,
      wide: 1536,
    })
  })

  it("keeps the script mirror equal to the CSS theme", () => {
    expect(IX_BREAKPOINTS).toEqual(cssBreakpoints())
  })

  it("orders the thresholds", () => {
    const widths = Object.values(IX_BREAKPOINTS)
    expect([...widths].sort((a, b) => a - b)).toEqual(widths)
  })

  it.each<[number, IxTier]>([
    [390, "phone"],
    [639, "phone"],
    [640, "phone"],
    [833, "phone"],
    [834, "tablet"],
    [1024, "tablet"],
    [1279, "tablet"],
    [1280, "compact"],
    [1439, "compact"],
    [1440, "laptop"],
    [1535, "laptop"],
    [1536, "wide"],
    [2560, "wide"],
  ])("resolves %ipx to the %s tier", (width, tier) => {
    expect(resolveTier(width)).toBe(tier)
  })

  it("never leaves a width without a tier", () => {
    for (let width = 0; width <= 3840; width += 1) {
      expect(["phone", "tablet", "compact", "laptop", "wide"]).toContain(resolveTier(width))
    }
  })
})
