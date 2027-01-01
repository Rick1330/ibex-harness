import { expect, test } from "@playwright/test"
import type { BrowserContext, Page } from "@playwright/test"

import {
  THEMES,
  directiveId,
  captureParity,
  expectNoAxeViolations,
  expectNoHorizontalOverflow,
  resetFixtureApi,
  seedOperatorCookies,
  sessionId,
  setTheme,
  waitForBrandMark,
  waitForHydration,
} from "./live-parity-helpers"

const memoryId = "44444444-4444-4444-8444-444444444444"
const agentId = "33333333-3333-4333-8333-333333333333"
const traceId = "trace-live-1"
const erasureJobId = "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f"
const runId = "11111111-1111-4111-8111-111111111111"

async function seedParityContext(context: BrowserContext): Promise<void> {
  const page = await context.newPage()
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.close()
}

const DIRECTIVE_VERSIONS_LABEL =
  "Directive versions from operator.directives.read.v1. Change notes and per-version p95 are not in the contract and are marked not exposed."

/**
 * Assert one live core detail list rendered by `IxDataTable` in the shape for
 * the current viewport: at desktop the accessible table carries its column
 * headers and the card list is absent; below the compact breakpoint the same
 * rows render as cards (with their field labels) and the table is absent, so
 * the record stays reachable without horizontal scrolling.
 */
function expectedListShape(page: Page): "table" | "cards" {
  return (page.viewportSize()?.width ?? 0) >= 1280 ? "table" : "cards"
}

async function expectListShape(
  page: Page,
  options: { label: string; header: string; cardField: string },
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
  await expect(card).toContainText(options.cardField)
  await expect(page.locator("table.ix-data-table")).toHaveCount(0)
}

/**
 * The Timeline tab's "Turns as lanes" matrix: each turn column is a selectable
 * button with `aria-pressed`; the selected column's lane cells carry
 * `data-selected="true"`. Leaves the default (first) column selected so the
 * second pass of the parity loop starts deterministic.
 */
async function verifySelectableTurnLanes(page: Page): Promise<void> {
  const panel = page.getByRole("tabpanel", { name: "Timeline" })
  await expect(
    panel.getByText("Select a turn to inspect its context and response.", { exact: true }),
  ).toBeVisible()
  const lanes = panel.getByRole("region", { name: "Turns as lanes, scrollable" })
  const turnButtons = lanes.getByRole("button", { name: /^Turn \d+/ })
  const count = await turnButtons.count()
  expect(count).toBeGreaterThan(0)

  const first = lanes.getByRole("button", { name: /^Turn 1\b/ })
  await expect(first).toHaveAttribute("aria-pressed", "true")
  await expect(lanes.locator('button[aria-pressed="true"]')).toHaveCount(1)

  const firstTurnId = await first.getAttribute("data-turn")
  expect(firstTurnId).toBeTruthy()
  const selectedCells = lanes.locator('[data-selected="true"]')
  expect(await selectedCells.count()).toBeGreaterThan(0)
  for (const cell of await selectedCells.all()) {
    await expect(cell).toHaveAttribute("data-turn", firstTurnId!)
  }

  if (count > 1) {
    const second = turnButtons.nth(1)
    await second.click()
    await expect(second).toHaveAttribute("aria-pressed", "true")
    await expect(first).toHaveAttribute("aria-pressed", "false")
    await expect(lanes.locator('button[aria-pressed="true"]')).toHaveCount(1)
    const secondTurnId = await second.getAttribute("data-turn")
    expect(secondTurnId).toBeTruthy()
    for (const cell of await selectedCells.all()) {
      await expect(cell).toHaveAttribute("data-turn", secondTurnId!)
    }
    await first.click()
    await expect(first).toHaveAttribute("aria-pressed", "true")
    await expect(second).toHaveAttribute("aria-pressed", "false")
  } else {
    await expect(turnButtons).toHaveCount(1)
  }
}

/**
 * Drive one detail route through the parity loop: load it at desktop width,
 * assert the route rendered, axe both themes, then hold it at 390 with no
 * horizontal overflow and axe both themes again. A fresh page per route keeps a
 * long-lived renderer's Nuxt dev module graph from accumulating across reloads;
 * the caller supplies the route-specific assertions.
 */
async function checkParityRoute(
  context: BrowserContext,
  route: { path: string; name: string },
  verify: (page: Page) => Promise<void>,
): Promise<void> {
  const page = await context.newPage()
  try {
    await page.setViewportSize({ width: 1600, height: 1000 })
    await page.goto(route.path)
    await waitForHydration(page)
    await verify(page)
    for (const theme of THEMES) {
      await setTheme(page, theme.dark)
      await waitForBrandMark(page, theme.mark)
      await captureParity(page, `${route.name}-1600-${theme.name}`)
      await expectNoAxeViolations(page)
    }

    await page.setViewportSize({ width: 390, height: 844 })
    await verify(page)
    await expectNoHorizontalOverflow(page, `${route.name} 390`)
    for (const theme of THEMES) {
      await setTheme(page, theme.dark)
      await captureParity(page, `${route.name}-390-${theme.name}`)
      await expectNoAxeViolations(page)
    }
  } finally {
    await page.close()
  }
}

test("live parity: session detail tabs stay live, axe-clean and hold at 390", async ({ context }) => {
  test.setTimeout(240_000)
  await seedParityContext(context)

  const routes = [
    { path: `/sessions/${sessionId}`, name: "session-conversation", tab: "Conversation" },
    { path: `/sessions/${sessionId}/timeline`, name: "session-timeline", tab: "Timeline" },
    { path: `/sessions/${sessionId}/memories`, name: "session-memories", tab: "Memories" },
    { path: `/sessions/${sessionId}/evidence`, name: "session-evidence", tab: "Evidence" },
    { path: `/sessions/${sessionId}/raw`, name: "session-raw", tab: "Raw" },
  ]

  for (const route of routes) {
    await checkParityRoute(context, route, async (page) => {
      await expect(page.getByText("ext-a-1", { exact: true }).first()).toBeVisible()
      await expect(page.getByRole("tabpanel", { name: route.tab })).toBeVisible()
      await expect(page.getByRole("tab", { name: new RegExp(`^${route.tab}`) })).toHaveAttribute(
        "aria-selected",
        "true",
      )
      await expect(page.getByText("Session not found")).toHaveCount(0)
      await expect(page.getByText("Session record unavailable")).toHaveCount(0)
      if (route.name === "session-timeline") await verifySelectableTurnLanes(page)
    })
  }
})

test("live parity: memory detail tabs stay live, axe-clean and hold at 390", async ({ context }) => {
  test.setTimeout(240_000)
  await seedParityContext(context)

  const routes = [
    { path: `/memories/${memoryId}`, name: "memory-overview", heading: "Where this came from" },
    { path: `/memories/${memoryId}/history`, name: "memory-history", heading: "Lifecycle events" },
    { path: `/memories/${memoryId}/retrievals`, name: "memory-retrievals", heading: "Retrievals per day" },
    {
      path: `/memories/${memoryId}/lineage`,
      name: "memory-lineage",
      heading: "Memory lineage",
      lineage: true,
    },
    { path: `/memories/${memoryId}/evidence`, name: "memory-evidence", heading: "Write evidence" },
  ]

  for (const route of routes) {
    await checkParityRoute(context, route, async (page) => {
      await expect(page.getByText(memoryId, { exact: true }).first()).toBeVisible()
      await expect(page.getByRole("heading", { name: route.heading, exact: true })).toBeVisible()
      if ("lineage" in route && route.lineage) {
        const map = page.getByRole("region", { name: "Memory lineage map" })
        await expect(map).toBeVisible()
        await expect(map).toContainText("No source session recorded")
        await expect(map).toContainText("3 recorded retrievals")
        const chain = page.locator("ol.chain")
        await expect(chain).toBeVisible()
        await expect(chain).toContainText("Extracted · confidence 0.80")
        await expect(chain).toContainText(`${memoryId} · active`)
      }
      await expect(page.getByText("Memory not found")).toHaveCount(0)
      await expect(page.getByText("Memory record unavailable")).toHaveCount(0)
    })
  }
})

test("live parity: agent detail tabs stay live and hold at 390", async ({ context }) => {
  test.setTimeout(240_000)
  await seedParityContext(context)

  const routes = [
    { path: `/agents/${agentId}`, name: "agent-behavior", heading: "Support Agent" },
    { path: `/agents/${agentId}/sessions`, name: "agent-sessions", heading: "Sessions of this agent" },
    { path: `/agents/${agentId}/memories`, name: "agent-memories", heading: "Memories of this agent" },
    { path: `/agents/${agentId}/directive`, name: "agent-directive", heading: "Versions" },
    { path: `/agents/${agentId}/configuration`, name: "agent-configuration", heading: "Model and provider" },
  ]

  for (const route of routes) {
    await checkParityRoute(context, route, async (page) => {
      await expect(page.getByRole("heading", { name: "Support Agent", exact: true })).toBeVisible()
      await expect(page.locator("dd").filter({ hasText: agentId }).first()).toBeVisible()
      await expect(page.getByRole("heading", { name: route.heading, exact: true })).toBeVisible()
      await expect(page.getByText("Agent not found")).toHaveCount(0)
      await expect(page.getByText("Agent record unavailable")).toHaveCount(0)
      if (route.name === "agent-behavior") {
        await expectListShape(page, { label: "Recent sessions", header: "Session", cardField: "External id" })
      }
      if (route.name === "agent-directive") {
        await expectListShape(page, {
          label: DIRECTIVE_VERSIONS_LABEL,
          header: "Version",
          cardField: "Published",
        })
      }
    })
  }
})

test("live parity: compact display is browser-local, persists across reload and clears", async ({ page }) => {
  test.setTimeout(90_000)
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto("/settings?section=display")
  await waitForHydration(page)

  const root = page.locator("html")
  const checkbox = page.getByRole("checkbox", { name: "Compact display" })
  const densityToken = () =>
    page.evaluate(() =>
      getComputedStyle(document.documentElement).getPropertyValue("--ix-table-row-height").trim(),
    )
  const storedDensity = () =>
    page.evaluate(() => window.localStorage.getItem("ibex-density"))

  await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible()
  await expect(checkbox).toBeVisible()
  await expect(checkbox).not.toBeChecked()
  await expect(root).not.toHaveClass(/\bcompact\b/)
  expect(await densityToken()).toBe("2.25rem")
  expect(await storedDensity()).toBeNull()

  await checkbox.check()
  await expect(checkbox).toBeChecked()
  await expect(root).toHaveClass(/\bcompact\b/)
  expect(await densityToken()).toBe("2rem")
  expect(await storedDensity()).toBe("compact")
  // The compact density stays readable in both themes with the checkbox control.
  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `settings-compact-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await page.reload()
  await waitForHydration(page)
  const reloaded = page.getByRole("checkbox", { name: "Compact display" })
  await expect(reloaded).toBeChecked()
  await expect(root).toHaveClass(/\bcompact\b/)
  expect(await densityToken()).toBe("2rem")

  await page.setViewportSize({ width: 390, height: 844 })
  await expect(reloaded).toBeVisible()
  await expectNoHorizontalOverflow(page, "settings compact 390")
  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `settings-compact-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await reloaded.uncheck()
  await expect(reloaded).not.toBeChecked()
  await expect(root).not.toHaveClass(/\bcompact\b/)
  expect(await densityToken()).toBe("2.25rem")
  expect(await storedDensity()).toBe("comfortable")
})

test("live parity: directive detail loads, keeps tab URLs and holds at 390", async ({ page }) => {
  test.setTimeout(180_000)
  await resetFixtureApi(page)
  await seedOperatorCookies(page)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto(`/directives/${directiveId}`)
  await waitForHydration(page)

  const heading = page.getByRole("heading", { name: "Support Agent · directive", exact: true })
  await expect(heading).toBeVisible()
  await expect(page.getByText("Directive not found")).toHaveCount(0)
  await expect(page.getByText("Directive unavailable")).toHaveCount(0)

  const tablist = page.getByRole("tablist", { name: "Directive views" })
  await expect(tablist.getByRole("tab")).toHaveCount(5)
  for (const label of ["Versions", "Usage", "Diff", "Promotion", "Audit"]) {
    await expect(tablist.getByRole("tab", { name: new RegExp(`^${label}`) })).toBeVisible()
  }

  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await waitForBrandMark(page, theme.mark)
    await captureParity(page, `directive-detail-1600-${theme.name}`)
    await expectNoAxeViolations(page)
  }

  await tablist.getByRole("tab", { name: /^Usage/ }).click()
  await expect(page).toHaveURL(/tab=usage/)
  await expect(tablist.getByRole("tab", { name: /^Usage/ })).toHaveAttribute("aria-selected", "true")

  await page.setViewportSize({ width: 390, height: 844 })
  await expect(heading).toBeVisible()
  await expect(tablist.getByRole("tab", { name: /^Usage/ })).toHaveAttribute("aria-selected", "true")
  await expectNoHorizontalOverflow(page, "directive detail 390")
  for (const theme of THEMES) {
    await setTheme(page, theme.dark)
    await captureParity(page, `directive-detail-390-${theme.name}`)
    await expectNoAxeViolations(page)
  }
})

test("live parity: evidence deliveries and erasure receipt stay live and hold at 390", async ({ context }) => {
  test.setTimeout(180_000)
  await seedParityContext(context)

  await checkParityRoute(context, { path: "/evidence/deliveries", name: "evidence-deliveries" }, async (page) => {
    await expect(page.getByRole("heading", { name: "Deliveries", exact: true })).toBeVisible()
    const verdict = page.locator(".ix-verdict")
    await expect(
      verdict.getByRole("heading", { name: "14 deliveries did not settle.", exact: true }),
    ).toBeVisible()
    await expect(verdict).toContainText("6 pending, 2 in flight, 4 retrying and 2 dead-lettered.")
    await expect(page.getByText("Delivery counts unavailable")).toHaveCount(0)
  })

  await checkParityRoute(context, { path: `/evidence/erasure/${erasureJobId}`, name: "evidence-erasure" }, async (page) => {
    await expect(page.getByRole("heading", { name: /^Erasure receipt 7a31c0d4/ })).toBeVisible()
    await expect(page.getByRole("heading", { name: "Erasure failed in a store", exact: true })).toBeVisible()
    await expect(page.getByText("Deletion record unavailable")).toHaveCount(0)
    await expect(page.getByText("This erasure is not in the recorded window")).toHaveCount(0)
  })
})

test("live parity: explore trace detail and policy preview detail routes hold at 390", async ({ context }) => {
  test.setTimeout(240_000)
  await seedParityContext(context)

  await checkParityRoute(context, { path: `/explore/t/${traceId}`, name: "explore-trace" }, async (page) => {
    await expect(page.getByRole("heading", { name: `Trace ${traceId}`, exact: true })).toBeVisible()
    await expectListShape(page, {
      label: "Runs in this trace",
      header: "Certification",
      cardField: "Completeness",
    })
    await expect(page.getByText("Trace runs unavailable")).toHaveCount(0)
    await expect(page.getByText("No trace record for trace-live-1")).toHaveCount(0)
    await expect(page.getByRole("note", { name: "Illustrative preview" })).toHaveCount(0)
  })

  const policyRoutes = [
    { path: "/policies/rules/tools.approval", name: "policy-rule", heading: "Refund approval threshold" },
    { path: "/policies/snapshots/pol_2026_10_27_03", name: "policy-snapshot", heading: "pol_2026_10_27_03" },
    { path: "/policies/compare", name: "policy-compare", heading: "Compare snapshots" },
    { path: "/policies/resolve?run=run_77b031", name: "policy-resolve", heading: "Resolve a run" },
  ]

  for (const route of policyRoutes) {
    await checkParityRoute(context, route, async (page) => {
      const banner = page.getByRole("note", { name: "Illustrative preview" })
      await expect(banner).toBeVisible()
      await expect(banner).toContainText("Policies is a design preview.")
      await expect(banner).toContainText("No live operator data is rendered and no contract is claimed.")
      await expect(page.getByRole("heading", { name: route.heading, exact: true })).toBeVisible()
      await expect(page.getByRole("button", { name: "About this data: illustrative" }).first()).toBeVisible()
      await expect(page.getByRole("button", { name: "About this data: live" })).toHaveCount(0)
    })
  }
})

test("live parity: platform preview surfaces and explore run detail hold at 390, axe-clean", async ({ context }) => {
  test.setTimeout(420_000)
  await seedParityContext(context)

  const routes = [
    { path: "/audit", name: "preview-audit", label: "Audit log", preview: true },
    { path: "/incidents", name: "preview-incidents", label: "Incidents", preview: true },
    { path: "/drift", name: "preview-drift", label: "Drift", preview: true },
    { path: "/budgets", name: "preview-budgets", label: "Budgets", preview: true },
    { path: "/analytics", name: "preview-analytics", label: "Analytics", preview: true },
    { path: "/providers", name: "preview-providers", label: "Providers", preview: true },
    { path: "/mcp-tools", name: "preview-mcp-tools", label: "MCP tools", preview: true },
    { path: "/access", name: "preview-access", label: "Access", preview: true },
    { path: `/explore/r/${runId}`, name: "explore-run", label: `Run ${runId}`, preview: false },
  ]

  for (const route of routes) {
    await checkParityRoute(context, route, async (page) => {
      await expect(page.getByRole("heading", { name: route.label, exact: true, level: 1 })).toBeVisible()
      await expect(page.locator('.ix-verdict[data-tone="unavailable"]')).toHaveCount(0)
      const banner = page.getByRole("note", { name: "Illustrative preview" })
      if (!route.preview) {
        await expect(banner).toHaveCount(0)
        await expect(page.getByText("trace-live-1").first()).toBeVisible()
        await expect(page.getByText("Run evidence unavailable")).toHaveCount(0)
        return
      }
      await expect(banner).toBeVisible()
      await expect(banner).toContainText(`${route.label} is a design preview.`)
      await expect(banner).toContainText("No live operator data is rendered and no contract is claimed.")
      await expect(banner).toContainText(
        "Platform tier: this surface is not part of the memory/context console.",
      )
    })
  }
})
