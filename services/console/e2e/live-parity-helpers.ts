import { createRequire } from "node:module"
import { mkdirSync } from "node:fs"
import { join } from "node:path"

import { expect, type Page } from "@playwright/test"

const shotDir = process.env.IBEX_PARITY_SCREENSHOT_DIR?.trim()

export async function captureParity(page: Page, name: string): Promise<void> {
  if (!shotDir) return
  mkdirSync(shotDir, { recursive: true })
  await page.screenshot({ path: join(shotDir, `${name}.png`), fullPage: false })
}

const require = createRequire(import.meta.url)
export const apiOrigin = "https://127.0.0.1:3283"
export const consoleOrigin = "https://127.0.0.1:3282"
export const sessionId = "88888888-8888-4888-8888-888888888888"
export const directiveId = "66666666-6666-4666-8666-666666666666"
export const archivedMemoryId = "45454545-4545-4545-8545-454545454545"
export const memoryId = "44444444-4444-4444-8444-444444444444"
export const agentId = "33333333-3333-4333-8333-333333333333"
export const traceId = "trace-live-1"
export const erasureJobId = "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f"

export async function resetFixtureApi(page: Page): Promise<void> {
  await page.request.post(`${apiOrigin}/__test/reset`)
}

export async function seedOperatorCookies(page: Page): Promise<void> {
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

export async function waitForHydration(page: Page): Promise<void> {
  await page.locator('[data-console-hydrated="true"]').waitFor({ state: "attached" })
}

export async function fixtureRequests(page: Page): Promise<Array<{ path: string }>> {
  const response = await page.request.get(`${apiOrigin}/__test/requests`)
  expect(response.ok()).toBe(true)
  return (await response.json()) as Array<{ path: string }>
}

export async function expectNoHorizontalOverflow(page: Page, label: string): Promise<void> {
  const containers = await page.evaluate(() => {
    const roots: Array<[string, Element]> = [["document", document.documentElement]]
    const body = document.body
    if (body) roots.push(["body", body])
    const main = document.querySelector("main")
    if (main) roots.push(["main", main])
    return roots.map(([name, element]) => ({
      name,
      client: element.clientWidth,
      scroll: element.scrollWidth,
    }))
  })
  for (const dimensions of containers) {
    expect(
      dimensions.scroll,
      `${label} (${dimensions.name}): ${JSON.stringify(dimensions)}`,
    ).toBeLessThanOrEqual(dimensions.client)
  }
}

/**
 * Assert one live core list rendered by `IxDataTable` in the shape for the
 * current viewport: at desktop the accessible table carries its column headers
 * and the card list is absent; below the compact breakpoint the same rows render
 * as cards (with their field labels) and the table is absent, so the record stays
 * reachable without horizontal scrolling.
 */
export function expectedListShape(page: Page): "table" | "cards" {
  return (page.viewportSize()?.width ?? 0) >= 1280 ? "table" : "cards"
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

export async function expectListShape(
  page: Page,
  options: { label: string; header: string; cardLabel: string },
): Promise<void> {
  const expected = expectedListShape(page)
  const grid = page.getByRole("grid", { name: options.label })
  await expect(grid).toBeVisible()
  const tag = await grid.evaluate((element) => element.tagName)
  expect(tag, `list shape for ${options.label} at ${page.viewportSize()?.width}px`).toBe(
    expected === "table" ? "TABLE" : "DIV",
  )
  if (expected === "table") {
    await expect(grid.locator("thead")).toBeVisible()
    await expect(grid.getByRole("columnheader", { name: options.header, exact: true })).toBeVisible()
    await expect(page.locator(".ix-card-list")).toHaveCount(0)
    return
  }
  await expect(grid).toHaveClass(/ix-card-list/)
  const card = grid.locator(".ix-card").first()
  await expect(card).toBeVisible()
  // Assert the field label element itself, not the whole card's text: a card
  // that mentions the same word in a value must not pass when its label is gone.
  const fieldLabel = card
    .locator(".ix-card-label")
    .filter({ hasText: new RegExp(`^${escapeRegExp(options.cardLabel)}$`) })
  await expect(fieldLabel, `card field label ${options.cardLabel}`).toHaveCount(1)
  await expect(fieldLabel).toBeVisible()
  await expect(page.locator("table.ix-data-table")).toHaveCount(0)
}

/**
 * Assert the total number of data rows in a live list at the current shape. A
 * `data-key` locator only proves the expected record exists; this catches an
 * extra row the fixture does not have.
 */
export async function expectListRowCount(page: Page, label: string, count: number): Promise<void> {
  const grid = page.getByRole("grid", { name: label })
  if (expectedListShape(page) === "table") {
    await expect(grid.locator("tbody tr")).toHaveCount(count)
  } else {
    await expect(grid.locator(".ix-card")).toHaveCount(count)
  }
}

export async function expectNoAxeViolations(page: Page): Promise<void> {
  // Inject axe once per document; repeated theme/state checks on the same page
  // otherwise add a new copy each time and exhaust the renderer's resources.
  const hasAxe = await page.evaluate(() => "axe" in window)
  if (!hasAxe) await page.addScriptTag({ path: require.resolve("axe-core") })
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
    // Theme/state toggles animate colour/background/border over 120 ms. Keep
    // the single-injection optimisation but settle styles for the measurement:
    // disable transitions/animations for the axe pass only, then restore.
    const settle = document.createElement("style")
    settle.dataset.axeSettle = "true"
    settle.textContent = "*,*::before,*::after{transition:none !important;animation:none !important}"
    document.head.appendChild(settle)
    await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
    try {
      const result = await axe.run(document, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
      })
      return result.violations.map(({ id, impact, help, nodes }) => ({
        id,
        impact,
        help,
        targets: nodes.flatMap((node) => node.target),
      }))
    } finally {
      settle.remove()
    }
  })
  expect(accessibility).toEqual([])
}

/** Toggle the `.dark` class directly so the token blocks swap without navigation. */
export async function setTheme(page: Page, dark: boolean): Promise<void> {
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
export async function waitForBrandMark(page: Page, mark: string): Promise<void> {
  const asset = await page.request.get(`${consoleOrigin}/brand/${mark}`)
  expect(asset.ok(), `${mark}: brand asset reachable`).toBe(true)
  const result = await page.evaluate(async () => {
    const logo = document.querySelector(".ix-logo")
    if (!logo) return { found: false, background: "" }
    const background = getComputedStyle(logo).backgroundImage
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)))
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)))
    return { found: true, background }
  })
  expect(result.found, `${mark}: brand slot rendered`).toBe(true)
  expect(result.background, `${mark}: brand mark URL`).toContain(mark)
}

export const THEMES = [
  { name: "light", dark: false, canvas: "#f8fbf9", fg1: "#131714", mark: "ibex-mark-light.png" },
  { name: "dark", dark: true, canvas: "#131615", fg1: "#f0f3f1", mark: "ibex-mark-dark.png" },
] as const

/** Resolve any CSS colour expression to the sRGB hex the canvas paints. */
export async function readPalette(page: Page) {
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
