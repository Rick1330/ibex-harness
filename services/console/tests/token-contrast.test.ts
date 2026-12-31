import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * Token contrast gate.
 *
 * The baseline ratios are recomputed from `app/assets/css/main.css`, so the
 * palette cannot drift away from the published accessibility claim without
 * failing here.
 *
 * Method: parse the `:root` (light) and `.dark` blocks, resolve `var(--ix-*)`
 * aliases, convert OKLCH -> OKLab -> linear sRGB -> WCAG relative luminance, and
 * measure each foreground token against `--ix-surface` for the same theme. The
 * published numbers match that pairing to within 0.05, which is the evidence that
 * `surface` is the background they were measured against.
 *
 * Recompute note: the baseline numbers below were recomputed with this same
 * method for the exact site Console-demo palette (Console-demo parity PR 7) on
 * 2026-12-31: light is the cool-neutral `[data-theme="light"] .console` set with
 * a pure-white surface, dark is the `.console` default with `rgb()` paper/panel
 * values. Accent, selection and signal are monochrome ink per the demo (`--ice`
 * = `--ix-accent`); the floors themselves were not relaxed.
 */

const cssPath = path.resolve(import.meta.dirname, "../app/assets/css/main.css")
const css = readFileSync(cssPath, "utf8")

type Oklch = { l: number; c: number; h: number }

function extractBlock(selector: string): string {
  const start = css.indexOf(`${selector} {`)
  if (start === -1) throw new Error(`token block not found: ${selector}`)
  const open = css.indexOf("{", start)
  let depth = 0
  for (let index = open; index < css.length; index += 1) {
    if (css[index] === "{") depth += 1
    if (css[index] === "}") {
      depth -= 1
      if (depth === 0) return css.slice(open + 1, index)
    }
  }
  throw new Error(`unterminated token block: ${selector}`)
}

function parseTokens(block: string): Map<string, string> {
  const tokens = new Map<string, string>()
  for (const line of block.split("\n")) {
    const match = /^\s*(--ix-[a-z0-9-]+)\s*:\s*([^;]+);/i.exec(line)
    if (match) tokens.set(match[1]!, match[2]!.trim())
  }
  return tokens
}

function resolveToken(tokens: Map<string, string>, name: string, depth = 0): string {
  if (depth > 8) throw new Error(`token alias cycle at ${name}`)
  const value = tokens.get(name)
  if (!value) throw new Error(`token not declared: ${name}`)
  const alias = /^var\((--ix-[a-z0-9-]+)\)$/i.exec(value)
  if (alias) return resolveToken(tokens, alias[1]!, depth + 1)
  return value
}

function parseOklch(value: string): Oklch {
  const oklch = /^oklch\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\)$/i.exec(value)
  if (oklch) return { l: Number(oklch[1]), c: Number(oklch[2]), h: Number(oklch[3]) }

  // The dark demo block uses sRGB `rgb(r g b)` for paper/panel/lines. Convert
  // to OKLCH so every measurement below keeps one code path.
  const rgb = /^rgb\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\)$/i.exec(value)
  if (!rgb) throw new Error(`not an oklch or rgb colour: ${value}`)
  const [rL, gL, bL] = toLinear([Number(rgb[1]) / 255, Number(rgb[2]) / 255, Number(rgb[3]) / 255])
  const l = 0.4122214708 * rL + 0.5363325363 * gL + 0.0514459929 * bL
  const m = 0.2119034982 * rL + 0.6806995451 * gL + 0.1073969566 * bL
  const s = 0.0883024619 * rL + 0.2817188376 * gL + 0.6299787005 * bL
  const lRoot = Math.cbrt(l)
  const mRoot = Math.cbrt(m)
  const sRoot = Math.cbrt(s)
  const lightness = 0.2104542553 * lRoot + 0.793617785 * mRoot - 0.0040720468 * sRoot
  const a = 1.9779984951 * lRoot - 2.428592205 * mRoot + 0.4505937099 * sRoot
  const b = 0.0259040371 * lRoot + 0.7827717662 * mRoot - 0.808675766 * sRoot
  let h = (Math.atan2(b, a) * 180) / Math.PI
  if (h < 0) h += 360
  return { l: lightness, c: Math.hypot(a, b), h }
}

function toLinearRgb({ l: lightness, c, h }: Oklch): [number, number, number] {
  const radians = (h * Math.PI) / 180
  const a = c * Math.cos(radians)
  const b = c * Math.sin(radians)

  const lPrime = lightness + 0.3963377774 * a + 0.2158037573 * b
  const mPrime = lightness - 0.1055613458 * a - 0.0638541728 * b
  const sPrime = lightness - 0.0894841775 * a - 1.291485548 * b

  const l = lPrime ** 3
  const m = mPrime ** 3
  const s = sPrime ** 3

  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ]
}

const clamp01 = (value: number): number => Math.min(1, Math.max(0, value))

type Rgb = [number, number, number]

const toSrgb = (linear: Rgb): Rgb =>
  linear.map((channel) => {
    const value = clamp01(channel)
    return value <= 0.0031308 ? 12.92 * value : 1.055 * value ** (1 / 2.4) - 0.055
  }) as Rgb

const toLinear = (srgb: Rgb): Rgb =>
  srgb.map((channel) => (channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)) as Rgb

/**
 * `color-mix(in srgb, <colour> N%, transparent)` over a base, which is how the
 * diff tints are declared: the colour at weight N/100, composited in sRGB over
 * whatever is behind it. Mixing in sRGB (not in linear light) is what CSS does,
 * and it is what the browser and axe measured.
 */
function tintOver(tokens: Map<string, string>, colourToken: string, percent: number, baseToken: string): Rgb {
  const colour = toSrgb(toLinearRgb(parseOklch(resolveToken(tokens, colourToken))))
  const base = toSrgb(toLinearRgb(parseOklch(resolveToken(tokens, baseToken))))
  const weight = percent / 100
  return colour.map((channel, index) => channel * weight + base[index]! * (1 - weight)) as Rgb
}

/** WCAG relative luminance of an sRGB colour. */
function luminanceOf(srgb: Rgb): number {
  const [r, g, b] = toLinear(srgb)
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}

function ratioBetween(a: Rgb, b: Rgb): number {
  const la = luminanceOf(a)
  const lb = luminanceOf(b)
  const [lighter, darker] = la > lb ? [la, lb] : [lb, la]
  return (lighter + 0.05) / (darker + 0.05)
}

const srgbOf = (tokens: Map<string, string>, token: string): Rgb =>
  toSrgb(toLinearRgb(parseOklch(resolveToken(tokens, token))))

function relativeLuminance(colour: Oklch): number {
  const [r, g, b] = toLinearRgb(colour).map(clamp01) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrastRatio(foreground: Oklch, background: Oklch): number {
  const a = relativeLuminance(foreground)
  const b = relativeLuminance(background)
  const [lighter, darker] = a > b ? [a, b] : [b, a]
  return (lighter + 0.05) / (darker + 0.05)
}

const lightTokens = parseTokens(extractBlock(":root"))
const darkTokens = parseTokens(extractBlock(".dark"))

/** Contrast measured from the exact demo tokens: token on surface, dark / light. */
const published: Array<{ token: string; label: string; dark: number; light: number }> = [
  { token: "--ix-fg-1", label: "Primary text", dark: 15.1, light: 18.1 },
  { token: "--ix-fg-2", label: "Secondary text", dark: 9.1, light: 10.8 },
  { token: "--ix-fg-3", label: "Tertiary text", dark: 5.5, light: 5.5 },
  { token: "--ix-fg-off", label: "Disabled / off", dark: 3.4, light: 3.1 },
  { token: "--ix-accent", label: "Accent (ink)", dark: 15.1, light: 18.1 },
  { token: "--ix-memory", label: "Memory", dark: 7.6, light: 6.0 },
  { token: "--ix-ok", label: "Success", dark: 8.9, light: 6.2 },
  { token: "--ix-warn", label: "Warning", dark: 10.0, light: 5.4 },
  { token: "--ix-crit", label: "Critical", dark: 5.9, light: 5.4 },
  { token: "--ix-oxide", label: "Ink selection / annotation", dark: 15.1, light: 18.1 },
]

const TOLERANCE = 0.2

describe("v2 token contrast", () => {
  it("measures the published board 93 ratios from the tokens", () => {
    for (const row of published) {
      for (const [theme, tokens, expected] of [
        ["dark", darkTokens, row.dark],
        ["light", lightTokens, row.light],
      ] as const) {
        const foreground = parseOklch(resolveToken(tokens, row.token))
        const background = parseOklch(resolveToken(tokens, "--ix-surface"))
        const actual = contrastRatio(foreground, background)
        expect(
          Math.abs(actual - expected),
          `${row.label} (${row.token}) on surface in ${theme}: measured ${actual.toFixed(2)}, board ${expected.toFixed(1)}`,
        ).toBeLessThanOrEqual(TOLERANCE)
      }
    }
  })

  it("declares the same colour token set in both themes", () => {
    // Density constants are layout, not colour: they are declared once in the
    // light block and inherit in both themes, so they are excluded here.
    const layout = /(?:height|width|gutter)$/
    const colourTokens = (tokens: Map<string, string>): string[] =>
      [...tokens.keys()].filter((token) => !layout.test(token))
    const lightOnly = colourTokens(lightTokens)
      .filter((token) => !darkTokens.has(token))
      .sort()
    const darkOnly = colourTokens(darkTokens)
      .filter((token) => !lightTokens.has(token))
      .sort()
    expect(lightOnly, "tokens declared only in the light block are undefined under .dark").toEqual([])
    expect(darkOnly, "tokens declared only in .dark are undefined in light mode").toEqual([])
  })

  it("keeps every status token resolvable in both themes", () => {    for (const tokens of [lightTokens, darkTokens]) {
      for (const token of ["--ix-accent", "--ix-signal", "--ix-info", "--ix-info-tint", "--ix-memory", "--ix-ok", "--ix-warn", "--ix-crit"]) {
        expect(() => resolveToken(tokens, token)).not.toThrow()
      }
    }
  })

  it("keeps every tone's ink readable on its own tint", () => {
    // Board 93 measures each status colour on `surface`. A tinted chip puts that
    // text on the tint instead, so the ink tokens get their own 4.5:1 floor —
    // this is the rule the axe pass applies to a badge.
    const pairs: Array<[string, string]> = [
      ["--ix-ok-ink", "--ix-ok-tint"],
      ["--ix-warn-ink", "--ix-warn-tint"],
      ["--ix-crit-ink", "--ix-crit-tint"],
      ["--ix-info-ink", "--ix-info-tint"],
      ["--ix-info-ink", "--ix-accent-tint"],
      ["--ix-memory-ink", "--ix-memory-tint"],
    ]
    for (const [theme, tokens] of [
      ["dark", darkTokens],
      ["light", lightTokens],
    ] as const) {
      for (const [ink, tint] of pairs) {
        const ratio = contrastRatio(
          parseOklch(resolveToken(tokens, ink)),
          parseOklch(resolveToken(tokens, tint)),
        )
        expect(ratio, `${ink} on ${tint} in ${theme}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5)
      }
    }
  })

  it("keeps tertiary text readable on the selected-row surface and critical ink on its tint", () => {
    // Selected table rows paint their secondary text on `--ix-oxide-tint` (the
    // raised selected-row surface in the demo palette), and a critical status
    // pill paints `--ix-crit-ink` on `--ix-crit-tint`. Both are full-tint
    // backgrounds (not the 9% diff mixes), so each pairing keeps a 4.5:1 floor.
    const pairs: Array<[string, string]> = [
      ["--ix-fg-3", "--ix-oxide-tint"],
      ["--ix-crit-ink", "--ix-crit-tint"],
    ]
    for (const [theme, tokens] of [
      ["dark", darkTokens],
      ["light", lightTokens],
    ] as const) {
      for (const [ink, tint] of pairs) {
        const ratio = contrastRatio(
          parseOklch(resolveToken(tokens, ink)),
          parseOklch(resolveToken(tokens, tint)),
        )
        expect(ratio, `${ink} on ${tint} in ${theme}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5)
      }
    }
  })

  it("keeps diff text readable on the diff tint", () => {
    /**
     * The directive diff draws a line's text on a 9% tint of the same status
     * colour (`--diff-add-bg`, `--diff-remove-bg`), not on `surface`. Measuring
     * `--ix-ok` / `--ix-crit` against `surface` therefore cannot see this pair:
     * both pass there and both failed on the tint — 4.38:1 and 4.48:1 in the
     * light theme, which is what axe reported before the diff switched to the
     * `*-ink` tokens.
     *
     * The tint is composited over the two backgrounds a diff line can sit on.
     * `canvas` is the measured one (the light theme's panel body), `surface` is
     * the other, and the tighter of the two is the ratio that has to clear 4.5:1.
     */
    const rows: Array<{ label: string; ink: string; colour: string }> = [
      { label: "added line", ink: "--ix-ok-ink", colour: "--ix-ok" },
      { label: "removed line", ink: "--ix-crit-ink", colour: "--ix-crit" },
    ]
    for (const [theme, tokens] of [
      ["dark", darkTokens],
      ["light", lightTokens],
    ] as const) {
      for (const row of rows) {
        for (const base of ["--ix-canvas", "--ix-surface"]) {
          const background = tintOver(tokens, row.colour, 9, base)
          const ratio = ratioBetween(srgbOf(tokens, row.ink), background)
          expect(
            ratio,
            `${row.ink} on a 9% ${row.colour} tint over ${base} in ${theme}: ${ratio.toFixed(2)}`,
          ).toBeGreaterThanOrEqual(4.5)
        }
      }
    }
  })

  it("keeps the demo palette base and the ink selection/signal contract", () => {
    // The site Console demo's base is cool-neutral hue ~155, never the old 255
    // graphite / 240 ice hues; light uses the `[data-theme="light"] .console`
    // values and dark uses the `.console` defaults (rgb paper/panel/lines).
    const base = [
      "--ix-canvas",
      "--ix-nav",
      "--ix-surface",
      "--ix-raised",
      "--ix-overlay",
      "--ix-line-subtle",
      "--ix-line",
      "--ix-line-strong",
      "--ix-fg-1",
      "--ix-fg-2",
      "--ix-fg-3",
      "--ix-fg-off",
      "--ix-accent",
      "--ix-accent-ink",
      "--ix-accent-tint",
      "--ix-signal",
      "--ix-oxide",
      "--ix-oxide-tint",
    ]
    for (const [theme, tokens] of [
      ["dark", darkTokens],
      ["light", lightTokens],
    ] as const) {
      expect(tokens.has("--ix-oxide"), `${theme}: --ix-oxide missing`).toBe(true)
      expect(tokens.has("--ix-oxide-tint"), `${theme}: --ix-oxide-tint missing`).toBe(true)
      expect(resolveToken(tokens, "--ix-accent"), `${theme}: accent must be ink`).toBe(
        resolveToken(tokens, "--ix-fg-1"),
      )
      // Demo selection/annotation is ink (`--ice` = `--ix-accent`), with the
      // `raised` selected-row background.
      expect(resolveToken(tokens, "--ix-signal"), `${theme}: signal must be ink`).toBe(
        resolveToken(tokens, "--ix-accent"),
      )
      expect(resolveToken(tokens, "--ix-oxide"), `${theme}: oxide must be ink`).toBe(
        resolveToken(tokens, "--ix-accent"),
      )
      expect(resolveToken(tokens, "--ix-oxide-tint"), `${theme}: oxide tint must be raised`).toBe(
        resolveToken(tokens, "--ix-raised"),
      )
      if (theme === "light") {
        expect(
          resolveToken(tokens, "--ix-info"),
          `${theme}: info stays a distinct semantic status hue in light`,
        ).not.toBe(resolveToken(tokens, "--ix-accent"))
      } else {
        expect(
          resolveToken(tokens, "--ix-info"),
          `${theme}: dark info aliases the ink accent per console.css`,
        ).toBe(resolveToken(tokens, "--ix-accent"))
      }

      for (const token of base) {
        const { h } = parseOklch(resolveToken(tokens, token))
        expect(
          h >= 200 && h <= 280,
          `${token} in ${theme} still uses a cool hue (${h.toFixed(1)})`,
        ).toBe(false)
      }

      // Ink selection/annotation contrast (non-text UI floor 3:1) on both the
      // surface it marks and the raised selected-row background.
      const ink = parseOklch(resolveToken(tokens, "--ix-oxide"))
      for (const background of ["--ix-surface", "--ix-oxide-tint"]) {
        const ratio = contrastRatio(ink, parseOklch(resolveToken(tokens, background)))
        expect(ratio, `${theme}: --ix-oxide on ${background}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(3)
      }
    }
  })

  it("exposes the v2 colour variables to Tailwind through @theme inline", () => {
    for (const mapping of [
      "--color-info: var(--ix-info)",
      "--color-info-tint: var(--ix-info-tint)",
      "--color-signal: var(--ix-signal)",
      "--color-oxide: var(--ix-oxide)",
      "--color-oxide-tint: var(--ix-oxide-tint)",
      "--color-memory: var(--ix-memory)",
      "--color-memory-tint: var(--ix-memory-tint)",
      "--color-viz-1: var(--ix-viz-1)",
      "--color-cat-factual: var(--ix-cat-factual)",
      "--color-span-retrieval: var(--ix-span-retrieval)",
    ]) {
      expect(css, `@theme inline is missing ${mapping}`).toContain(mapping)
    }
  })

  it("keeps the shell geometry and density constants", () => {
    for (const [token, value] of [
      ["--ix-sidebar-width", "12.5rem"],
      ["--ix-top-bar-height", "3.5rem"],
      ["--ix-panel-header-height", "2.75rem"],
      ["--ix-query-bar-height", "2.5rem"],
      ["--ix-control-height", "2rem"],
      ["--ix-table-row-height", "2.25rem"],
      ["--ix-table-header-height", "2rem"],
      ["--ix-tab-height", "2.375rem"],
      ["--ix-page-gutter", "1.25rem"],
      ["--ix-top-bar-gutter", "1.25rem"],
    ]) {
      expect(lightTokens.get(token), `${token} must be ${value}`).toBe(value)
    }
  })
})
