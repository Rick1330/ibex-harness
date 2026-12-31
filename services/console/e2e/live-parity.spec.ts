import { createRequire } from "node:module"
import { mkdirSync } from "node:fs"
import { join } from "node:path"

import { expect, type Page, test } from "@playwright/test"

const shotDir = process.env.IBEX_PARITY_SCREENSHOT_DIR?.trim()

async function captureParity(page: Page, name: string): Promise<void> {
  if (!shotDir) return
  mkdirSync(shotDir, { recursive: true })
  await page.screenshot({ path: join(shotDir, `${name}.png`), fullPage: false })
}

/**
 * Console-demo parity PR 1 — visual-system smoke.
 *
 * Checks the shipped warm paper/carbon tokens, the monochrome ink accent, the
 * oxide annotation hue, shell geometry and the brand mark against the live
 * stack in both themes, and guards the parity work with an axe pass.
 */

const require = createRequire(import.meta.url)
const apiOrigin = "https://127.0.0.1:3283"
const consoleOrigin = "https://127.0.0.1:3282"

async function resetFixtureApi(page: Page): Promise<void> {
  await page.request.post(`${apiOrigin}/__test/reset`)
}

async function seedOperatorCookies(page: Page): Promise<void> {
  await page.context().addCookies([
    {
      name: "ibex_session",
      value: "fixture-access-secret",
      url: consoleOrigin,
      httpOnly: true,
      secure: true,
      sameSite: "Lax",
    },
  ])
}

async function waitForHydration(page: Page): Promise<void> {
  await page.locator('[data-console-hydrated="true"]').waitFor({ state: "attached" })
}

async function expectNoAxeViolations(page: Page): Promise<void> {
  await page.addScriptTag({ path: require.resolve("axe-core") })
  const accessibility = await page.evaluate(async () => {
    const axe = (window as Window & {
      axe?: {
        run: (
          context: Document,
          options: object,
        ) => Promise<{
          violations: Array<{
            id: string
            impact: string | null
            help: string
            nodes: Array<{ target: string[] }>
          }>
        }>
      }
    }).axe
    if (!axe) throw new Error("axe-core did not load")
    const result = await axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
    })
    return result.violations.map(({ id, impact, help, nodes }) => ({
      id,
      impact,
      help,
      targets: nodes.flatMap((node) => node.target),
    }))
  })
  expect(accessibility).toEqual([])
}

/** Toggle the `.dark` class directly so the token blocks swap without navigation. */
async function setTheme(page: Page, dark: boolean): Promise<void> {
  await page.evaluate((isDark) => {
    document.documentElement.classList.toggle("dark", isDark)
  }, dark)
}

/**
 * Wait until the theme's brand PNG has decoded and the logo has painted, so a
 * screenshot cannot capture the empty slot while the light asset is still in
 * flight (the app starts dark). The decoded width is the real load assertion;
 * checking the computed `background-image` string alone would pass on a 404.
 */
async function waitForBrandMark(page: Page, mark: string): Promise<void> {
  const result = await page.evaluate(async () => {
    const logo = document.querySelector(".ix-logo")
    if (!logo) return { found: false, background: "", width: 0 }
    const background = getComputedStyle(logo).backgroundImage
    const match = /url\(["']?(.*?)["']?\)/.exec(background)
    if (!match) return { found: true, background, width: 0 }
    const image = new Image()
    image.src = match[1]!
    try {
      await image.decode()
    } catch {
      return { found: true, background, width: 0 }
    }
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)))
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)))
    return { found: true, background, width: image.naturalWidth }
  })
  expect(result.found, `${mark}: brand slot rendered`).toBe(true)
  expect(result.background, `${mark}: brand mark URL`).toContain(mark)
  expect(result.width, `${mark}: brand image decoded`).toBeGreaterThan(0)
}

function hexChannels(hex: string): [number, number, number] {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex)
  if (!match) throw new Error(`not a hex colour: ${hex}`)
  return [parseInt(match[1]!, 16), parseInt(match[2]!, 16), parseInt(match[3]!, 16)]
}

/** Resolve any CSS colour expression to the sRGB hex the canvas paints. */
async function readPalette(page: Page) {
  return page.evaluate(() => {
    const canvas = document.createElement("canvas")
    canvas.width = 1
    canvas.height = 1
    const context = canvas.getContext("2d")
    if (!context) throw new Error("2d canvas unavailable")
    // Paint one pixel with the colour so oklch()/rgb()/hex all normalise to sRGB.
    const normalize = (value: string): string => {
      context.clearRect(0, 0, 1, 1)
      context.fillStyle = "#000000"
      context.fillStyle = value
      context.fillRect(0, 0, 1, 1)
      const [r, g, b] = context.getImageData(0, 0, 1, 1).data
      return `#${[r!, g!, b!].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`
    }
    const probe = (expression: string): string => {
      const element = document.createElement("span")
      element.style.color = expression
      document.body.appendChild(element)
      const value = getComputedStyle(element).color
      element.remove()
      return normalize(value)
    }
    const token = (name: string): string => normalize(getComputedStyle(document.documentElement).getPropertyValue(name))
    return {
      canvas: normalize(getComputedStyle(document.body).backgroundColor),
      surface: token("--ix-surface"),
      line: token("--ix-line"),
      accent: probe("var(--ix-accent)"),
      fg1: probe("var(--ix-fg-1)"),
      oxide: probe("var(--ix-oxide)"),
      signal: probe("var(--ix-signal)"),
    }
  })
}

const THEMES = [
  { name: "light", dark: false, canvas: "#f8f7f2", fg1: "#181b19", mark: "ibex-mark-light.png" },
  { name: "dark", dark: true, canvas: "#131615", fg1: "#f0f3f1", mark: "ibex-mark-dark.png" },
] as const

test("live parity: warm tokens, oxide annotation, shell geometry and brand mark", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible()
  await expect(page.getByText(/Live Workspace · live-workspace/)).toBeVisible()
  await expect(page.getByText("Acme Corp")).toHaveCount(0)

  // Shell constants are unchanged by the visual pass.
  const geometry = await page.evaluate(() => {
    const root = getComputedStyle(document.documentElement)
    const header = document.querySelector("header")
    const sidebar = document.querySelector('[data-slot="sidebar"]')
    return {
      sidebarWidthToken: root.getPropertyValue("--ix-sidebar-width").trim(),
      topBarHeightToken: root.getPropertyValue("--ix-top-bar-height").trim(),
      headerHeight: header ? Math.round(header.getBoundingClientRect().height) : null,
      sidebarWidth: sidebar ? Math.round(sidebar.getBoundingClientRect().width) : null,
    }
  })
  expect(geometry.sidebarWidthToken).toBe("15.5rem")
  expect(geometry.topBarHeightToken).toBe("3.25rem")
  expect(geometry.headerHeight).toBe(52)
  expect(geometry.sidebarWidth).toBe(248)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    const palette = await readPalette(page)
    expect(palette.canvas, `${theme.name}: body canvas`).toBe(theme.canvas)
    expect(palette.accent, `${theme.name}: accent is ink`).toBe(theme.fg1)
    expect(palette.fg1, `${theme.name}: ink`).toBe(theme.fg1)
    expect(palette.signal, `${theme.name}: signal is oxide`).toBe(palette.oxide)
    const [oxideRed, , oxideBlue] = hexChannels(palette.oxide)
    expect(oxideRed, `${theme.name}: oxide is a warm hue`).toBeGreaterThan(oxideBlue)

    // Panel radius and warm border; brand mark is theme-aware.
    const panel = await page.evaluate(() => {
      const node = document.querySelector(".ix-panel")
      if (!node) return null
      const canvas = document.createElement("canvas")
      canvas.width = 1
      canvas.height = 1
      const context = canvas.getContext("2d")
      if (!context) throw new Error("2d canvas unavailable")
      const normalize = (value: string): string => {
        context.clearRect(0, 0, 1, 1)
        context.fillStyle = "#000000"
        context.fillStyle = value
        context.fillRect(0, 0, 1, 1)
        const [r, g, b] = context.getImageData(0, 0, 1, 1).data
        return `#${[r!, g!, b!].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`
      }
      const style = getComputedStyle(node)
      return { radius: style.borderTopLeftRadius, border: normalize(style.borderTopColor) }
    })
    expect(panel, `${theme.name}: panel rendered`).not.toBeNull()
    expect(panel?.radius).toBe("9px")
    expect(panel?.border, `${theme.name}: panel border is warm line`).toBe(palette.line)

    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `overview-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: agents detail stays live and axe-clean in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto("/agents")
  await waitForHydration(page)
  await page.getByRole("link", { name: "Support Agent" }).click()
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Support Agent", exact: true })).toBeVisible()
  await expect(
    page.locator("dd").filter({ hasText: "33333333-3333-4333-8333-333333333333" }),
  ).toBeVisible()
  await expect(page.getByText("Acme Corp")).toHaveCount(0)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `agents-detail-1440-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: warm canvas and shell hold at the mobile width", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible()

  const headerHeight = await page.evaluate(() => {
    const header = document.querySelector("header")
    return header ? Math.round(header.getBoundingClientRect().height) : null
  })
  expect(headerHeight).toBe(52)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    const palette = await readPalette(page)
    expect(palette.canvas, `${theme.name}: mobile canvas`).toBe(theme.canvas)
    expect(palette.accent, `${theme.name}: mobile accent is ink`).toBe(theme.fg1)
    expect(palette.signal).toBe(palette.oxide)
    await captureParity(page, `overview-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})
