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
const sessionId = "88888888-8888-4888-8888-888888888888"
const directiveId = "66666666-6666-4666-8666-666666666666"
const archivedMemoryId = "45454545-4545-4545-8545-454545454545"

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
  // Both live timeseries reads resolved before the baseline screenshots.
  await expect(page.locator('[data-chart-readout="runs"]')).toBeVisible()
  await expect(page.locator('[data-chart-readout="latency"]')).toBeVisible()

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

test("live parity: overview chart readouts, bucket selection and chart data use the live timeseries", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/")
  await waitForHydration(page)

  const runsReadout = page.locator('[data-chart-readout="runs"]')
  await expect(runsReadout).toBeVisible()
  await expect(runsReadout).toContainText(/Select a bucket to inspect/)
  const runsPlot = page.locator('[data-chart-plot="runs"]')
  await expect(runsPlot).toHaveAttribute("tabindex", "0")
  await runsPlot.focus()
  await page.keyboard.press("ArrowRight")
  await expect(runsReadout).toContainText(/runs?/)
  await expect(runsReadout).toContainText(/covered|partial|still open/)
  const firstRunReadout = await runsReadout.innerText()
  await page.keyboard.press("End")
  await expect(runsReadout).not.toHaveText(firstRunReadout)
  const endRunReadout = await runsReadout.innerText()

  const runsSurface = page.locator('[data-chart-plot-surface="runs"]')
  const runsBox = await runsSurface.boundingBox()
  expect(runsBox).not.toBeNull()
  await runsSurface.hover({ position: { x: runsBox!.width * 0.25, y: runsBox!.height / 2 } })
  await expect(runsReadout).not.toHaveText(endRunReadout)
  const hoverRunReadout = await runsReadout.innerText()
  await runsSurface.click({ position: { x: runsBox!.width * 0.75, y: runsBox!.height / 2 } })
  await expect(runsReadout).not.toHaveText(hoverRunReadout)

  const latencyReadout = page.locator('[data-chart-readout="latency"]')
  await expect(latencyReadout).toBeVisible()
  await expect(latencyReadout).toContainText(/Select a point to inspect/)
  const latencyPlot = page.locator('[data-chart-plot="latency"]')
  await latencyPlot.focus()
  await page.keyboard.press("ArrowRight")
  await expect(latencyReadout).toContainText(/p50/)
  await expect(latencyReadout).toContainText(/p95/)
  const firstLatencyReadout = await latencyReadout.innerText()
  await page.keyboard.press("End")
  await expect(latencyReadout).not.toHaveText(firstLatencyReadout)
  const endLatencyReadout = await latencyReadout.innerText()
  const latencyBox = await latencyPlot.boundingBox()
  expect(latencyBox).not.toBeNull()
  await latencyPlot.hover({ position: { x: latencyBox!.width * 0.25, y: latencyBox!.height / 2 } })
  await expect(latencyReadout).not.toHaveText(endLatencyReadout)
  const hoverLatencyReadout = await latencyReadout.innerText()
  await latencyPlot.click({ position: { x: latencyBox!.width * 0.75, y: latencyBox!.height / 2 } })
  await expect(latencyReadout).not.toHaveText(hoverLatencyReadout)

  const chartData = page.locator("details[data-chart-data]")
  await expect.poll(() => chartData.evaluate((element) => (element as HTMLDetailsElement).open)).toBe(false)
  await chartData.locator("summary").click()
  await expect.poll(() => chartData.evaluate((element) => (element as HTMLDetailsElement).open)).toBe(true)

  const runsTable = chartData.getByRole("table", { name: /Runs and errors per 15m bucket/ })
  await expect(runsTable).toBeVisible()
  // A rolling 24h window on the API's default 15m bucket policy has 96 or 97
  // grid-aligned rows depending on whether the observation lands on a boundary.
  const runRows = await runsTable.locator("tbody tr").count()
  expect(runRows).toBeGreaterThanOrEqual(96)
  expect(runRows).toBeLessThanOrEqual(97)
  const latencyTable = chartData.getByRole("table", { name: /p50 and p95 latency per 15m bucket/ })
  await expect(latencyTable).toBeVisible()
  const latencyRows = await latencyTable.locator("tbody tr").count()
  expect(latencyRows).toBeGreaterThanOrEqual(96)
  expect(latencyRows).toBeLessThanOrEqual(97)
  await expect(chartData.getByText("15m buckets")).toHaveCount(2)
  await expectNoAxeViolations(page)
})

test("live parity: explore renders the live list, served preview duration and both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/explore")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Explore", exact: true })).toBeVisible()
  const row = page.locator("[data-run-row]")
  await expect(row).toHaveCount(1)
  await expect(row).toContainText("trace-live-1")
  await expect(row).toContainText("Support Agent")
  await expect(page.locator('[data-chart-readout="runs"]')).toBeVisible()
  await expect(page.locator('[data-chart-readout="runs"]')).toContainText(/Select a bucket to inspect/)

  const preview = page.locator('[data-ix-preview="column"]')
  await expect(preview).toBeVisible()
  await expect(preview.getByText("Support Agent", { exact: true })).toBeVisible()
  await expect(preview.locator("dl > div").filter({ hasText: "Duration" })).toContainText("12 ms")

  await row.getByText("Support Agent").click()
  await expect(row).toHaveAttribute("data-selected", "true")

  // A click on the brushable Explore chart inspects a bucket without writing a
  // one-bucket brush window to the URL.
  const exploreUrl = page.url()
  const exploreReadout = page.locator('[data-chart-readout="runs"]')
  const exploreSurface = page.locator('[data-chart-plot-surface="runs"]')
  const exploreBox = await exploreSurface.boundingBox()
  expect(exploreBox).not.toBeNull()
  await exploreSurface.click({ position: { x: exploreBox!.width * 0.4, y: exploreBox!.height / 2 } })
  await expect(exploreReadout).not.toContainText(/Select a bucket to inspect/)
  expect(page.url()).toBe(exploreUrl)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `explore-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: explore holds at the mobile width in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/explore")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Explore", exact: true })).toBeVisible()
  await expect(page.locator("[data-run-row]")).toHaveCount(1)
  await expect(page.locator('[data-chart-readout="runs"]')).toBeVisible()
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `explore-390-${theme.name}`)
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

test("live parity: agents list saved views, columns, selection and preview stay live", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/agents")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Agents", exact: true })).toBeVisible()
  const row = page.locator("[data-agent-row]")
  await expect(row).toHaveCount(1)
  await expect(page.getByRole("link", { name: "Support Agent" })).toBeVisible()
  await expect(row.getByText("support-agent", { exact: true })).toBeVisible()
  await expect(page.getByText("openai · gpt-4.1")).toBeVisible()
  await expect(row.getByText("42", { exact: true })).toBeVisible()

  const savedViews = page.getByRole("group", { name: "Saved views" })
  await savedViews.getByRole("button", { name: "Active" }).click()
  await expect(page).toHaveURL(/status=active/)
  await expect(page).toHaveURL(/view=active/)
  await expect(savedViews.getByRole("button", { name: "Active" })).toHaveAttribute("aria-pressed", "true")
  await savedViews.getByRole("button", { name: "Paused" }).click()
  await expect(page).toHaveURL(/status=paused/)
  await expect(page).toHaveURL(/view=paused/)
  await savedViews.getByRole("button", { name: "All agents" }).click()
  await expect(page).toHaveURL(/view=all/)
  await expect(page).not.toHaveURL(/status=/)
  await expect(savedViews.getByRole("button", { name: "All agents" })).toHaveAttribute("aria-pressed", "true")

  const columnsTrigger = page.getByRole("button", { name: "Columns" })
  await columnsTrigger.click()
  const tokensSwitch = page.getByRole("switch", { name: "Tokens" })
  await expect(tokensSwitch).toHaveAttribute("aria-checked", "true")
  await tokensSwitch.click()
  await expect(page.getByRole("columnheader", { name: "Tokens", exact: true })).toHaveCount(0)
  await page.keyboard.press("Escape")
  await expect(columnsTrigger).toBeFocused()
  await expect(columnsTrigger).toHaveAttribute("aria-expanded", "false")
  await columnsTrigger.click()
  await page.getByRole("switch", { name: "Tokens" }).click()
  await expect(page.getByRole("columnheader", { name: "Tokens", exact: true })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(columnsTrigger).toBeFocused()

  const preview = page.locator('[data-ix-preview="column"]')
  await expect(preview).toBeVisible()
  const agentPreview = preview.locator("[data-agent-preview]")
  await expect(agentPreview).toContainText("Support Agent")
  await expect(agentPreview).toContainText("support-agent")
  await expect(agentPreview).toContainText("openai")
  await expect(agentPreview).toContainText("gpt-4.1")
  await expect(agentPreview).toContainText("prod, support")
  await expect(agentPreview).toContainText("901,234")
  await expect(agentPreview.locator("dl > div").filter({ hasText: "Directive" })).toContainText("v2")
  await expect(agentPreview.getByRole("link", { name: "Open agent" })).toBeVisible()
  await expect(agentPreview.getByRole("link", { name: "Sessions", exact: true })).toBeVisible()
  await expect(agentPreview.getByRole("link", { name: "Memories", exact: true })).toBeVisible()

  await row.click()
  await expect(row).toHaveAttribute("data-selected", "true")
  await page.keyboard.press("j")
  await expect(row).toHaveAttribute("data-selected", "true")
  await page.keyboard.press("k")
  await expect(row).toHaveAttribute("data-selected", "true")

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `agents-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await row.focus()
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/\/agents\/33333333-3333-4333-8333-333333333333/)
})

test("live parity: agents list holds at the mobile width in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/agents")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Agents", exact: true })).toBeVisible()
  await expect(page.locator("[data-agent-row]")).toHaveCount(1)
  await expect(page.getByRole("button", { name: "Preview" })).toBeVisible()
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `agents-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: sessions chart inspects buckets without brushing, previews served latency and stays live", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/sessions")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Sessions", exact: true })).toBeVisible()
  await expect(page.locator("tr[data-session-row]")).toHaveCount(1)
  const preview = page.locator('[data-ix-preview="column"]')
  await expect(preview).toBeVisible()
  await expect(preview.locator("dl > div").filter({ hasText: "Latency" })).toContainText("100 ms")

  const readout = page.locator('[data-chart-readout="sessions"]')
  await expect(readout).toBeVisible()
  await expect(readout).toContainText(/Select a bucket to inspect/)
  const plot = page.locator('[data-chart-plot="sessions"]')
  await expect(plot).toHaveAttribute("tabindex", "0")
  await plot.focus()
  await page.keyboard.press("ArrowRight")
  await expect(readout).toContainText(/session/)
  await expect(readout).toContainText(/covered|partial bucket|still open|gap before retention/)
  const firstReadout = await readout.innerText()
  await page.keyboard.press("End")
  await expect(readout).not.toHaveText(firstReadout)
  const endReadout = await readout.innerText()

  const surface = page.locator('[data-chart-plot-surface="sessions"]')
  const box = await surface.boundingBox()
  expect(box).not.toBeNull()
  await surface.hover({ position: { x: box!.width * 0.25, y: box!.height / 2 } })
  await expect(readout).not.toHaveText(endReadout)
  const hoverReadout = await readout.innerText()
  const urlBeforeClick = page.url()
  await surface.click({ position: { x: box!.width * 0.75, y: box!.height / 2 } })
  await expect(readout).not.toHaveText(hoverReadout)
  expect(page.url()).toBe(urlBeforeClick)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `sessions-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  const dragBox = await surface.boundingBox()
  expect(dragBox).not.toBeNull()
  const y = dragBox!.y + dragBox!.height / 2
  await page.mouse.move(dragBox!.x + dragBox!.width * 0.2, y)
  await page.mouse.down()
  await page.mouse.move(dragBox!.x + dragBox!.width * 0.65, y, { steps: 8 })
  await page.mouse.up()
  await expect(page).toHaveURL(/from=/)
  await expect(page).toHaveURL(/to=/)
})

test("live parity: sessions list holds at the mobile width in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/sessions")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Sessions", exact: true })).toBeVisible()
  await expect(page.locator("[data-session-row]")).toHaveCount(1)
  await expect(page.locator('[data-chart-readout="sessions"]')).toBeVisible()
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `sessions-390-${theme.name}`)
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

test("live parity: memories explain served status, link the session and rove row selection", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto(`/memories?session_id=${sessionId}`)
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Memories", exact: true })).toBeVisible()
  const rows = page.locator("tr[data-memory-row]")
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(0)).toHaveAttribute("data-selected", "true")
  await expect(rows.nth(0)).toHaveAttribute("tabindex", "0")
  await expect(rows.nth(1)).toHaveAttribute("tabindex", "-1")

  const preview = page.locator('[data-ix-preview="column"] [data-memory-preview]')
  await expect(preview).toBeVisible()
  await expect(preview.locator("[data-memory-status-explanation]")).toContainText(
    "Active: retrievable and eligible for context injection.",
  )
  await expect(preview.getByRole("link", { name: /session 88888888/ })).toHaveAttribute(
    "href",
    `/sessions/${sessionId}`,
  )

  await rows.nth(1).focus()
  await expect(rows.nth(1)).toHaveAttribute("data-selected", "true")
  await expect(rows.nth(1)).toHaveAttribute("tabindex", "0")
  await expect(rows.nth(0)).toHaveAttribute("tabindex", "-1")
  await expect(preview.locator("[data-memory-status-explanation]")).toContainText(
    "Archived: retained, but no longer retrieved.",
  )

  await page.keyboard.press("k")
  await expect(rows.nth(0)).toHaveAttribute("data-selected", "true")
  await expect(rows.nth(0)).toHaveAttribute("tabindex", "0")
  await expect(rows.nth(1)).toHaveAttribute("tabindex", "-1")
  // Roving focus follows selection so Enter/Space act on the selected row.
  await expect(rows.nth(0)).toBeFocused()

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `memories-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  // At 1280 the preview is a drawer, so focus can be checked not to open it.
  await page.setViewportSize({ width: 1280, height: 900 })
  await rows.nth(0).focus()
  await rows.nth(1).focus()
  await expect(rows.nth(1)).toHaveAttribute("data-selected", "true")
  await expect(page.locator('[data-ix-preview="drawer"]')).toHaveCount(0)
  await page.keyboard.press("Space")
  const drawer = page.locator('[data-ix-preview="drawer"]')
  await expect(drawer).toBeVisible()
  await expect(drawer.locator("[data-memory-preview]")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(drawer).toHaveCount(0)

  await rows.nth(1).focus()
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(new RegExp(`/memories/${archivedMemoryId}`))
})

test("live parity: memories cards hold at the mobile width in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/memories?session_id=${sessionId}`)
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Memories", exact: true })).toBeVisible()
  await expect(page.locator('[role="listitem"][data-memory-row]')).toHaveCount(2)
  await expect(page.getByText("Acme Corp")).toHaveCount(0)
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `memories-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  // Card Enter opens the selected memory detail, matching the table row.
  const firstCard = page.locator('[role="listitem"][data-memory-row]').first()
  await firstCard.focus()
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/\/memories\/[0-9a-f-]+/)
})

test("live parity: directives show rows, column switches and an open-directive route", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/directives")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Directives", exact: true })).toBeVisible()
  const row = page.locator(`tr[data-key="${directiveId}"]`)
  await expect(row).toHaveCount(1)
  await expect(row).toContainText("Support Agent")
  await expect(row).toContainText("v2")
  await expect(row).toContainText("system_first")

  const columnsTrigger = page.getByRole("button", { name: "Columns" })
  await columnsTrigger.click()
  const sessionsSwitch = page.getByRole("switch", { name: "Sessions, 7 d" })
  await expect(sessionsSwitch).toHaveAttribute("aria-checked", "true")
  await expect(page.getByRole("switch", { name: "p95 on live version" })).toHaveAttribute("aria-checked", "true")
  await sessionsSwitch.click()
  await expect(page.getByRole("columnheader", { name: "Sessions, 7 d" })).toHaveCount(0)
  await page.keyboard.press("Escape")
  await expect(columnsTrigger).toBeFocused()
  await expect(columnsTrigger).toHaveAttribute("aria-expanded", "false")

  await columnsTrigger.click()
  await page.getByRole("switch", { name: "Sessions, 7 d" }).click()
  await expect(page.getByRole("columnheader", { name: "Sessions, 7 d" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(columnsTrigger).toBeFocused()

  const openLink = page.getByRole("link", { name: "Open directive" })
  await expect(openLink).toBeVisible()
  await expect(openLink).toHaveAttribute("href", new RegExp(`^/directives/${directiveId}\\?return=`))

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `directives-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await openLink.click()
  await expect(page).toHaveURL(new RegExp(`/directives/${directiveId}`))
  await expect(page.getByRole("heading", { name: "Support Agent · directive", exact: true })).toBeVisible()
})

test("live parity: directives hold at the mobile width in both themes", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/directives")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Directives", exact: true })).toBeVisible()
  await expect(page.locator(`[data-key="${directiveId}"]`)).toHaveCount(1)
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `directives-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: evidence renders live summary reads, holds at 390 and stays axe-clean", async ({ page }) => {
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/evidence")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Evidence", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Evidence summary unavailable" })).toHaveCount(0)
  await expect(page.getByText("1,184", { exact: true }).first()).toBeVisible()
  await expect(page.getByText("1 erasure failed", { exact: true })).toBeVisible()
  await expect(page.getByText("2 deliveries poisoned", { exact: true })).toBeVisible()

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `evidence-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await page.setViewportSize({ width: 390, height: 844 })
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `evidence-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})
