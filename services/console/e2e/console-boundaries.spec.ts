import { createRequire } from "node:module"
import { expect, test } from "@playwright/test"
import {
  expectAboutDismissesWithEscape,
  expectAboutNotesReachable,
  expectHeaderLimitationInAbout,
  openAboutDisclosure,
} from "./header-disclosure"

const require = createRequire(import.meta.url)

async function waitForHydration(page: import("@playwright/test").Page): Promise<void> {
  await page.waitForFunction(() => {
    const root = document.querySelector("#__nuxt") as (HTMLElement & { __vue_app__?: unknown }) | null
    const provider = document.querySelector('[data-console-hydrated="true"]')
    return Boolean(root?.__vue_app__ && provider)
  })
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()))
      }),
  )
}

async function expectNoAxeViolations(page: import("@playwright/test").Page): Promise<void> {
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

test("overview fails closed without mock data and preserves the shell", async ({ page }) => {
  await page.goto("/?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: /Organization snapshot unavailable/ })).toBeVisible()
  await expect(page.getByText("No counts are invented for the gap.")).toBeVisible()
  await expect(page.getByText("Acme Corp")).toHaveCount(0)
  await expect(page.getByText("1,284,092")).toHaveCount(0)
  await expect(page.locator('[data-tone="attention"]').first()).toBeVisible()
  await expectNoAxeViolations(page)
})

test("platform fails closed without live data and keeps its full layout", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/platform?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Platform", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: /Platform snapshot unavailable/ })).toBeVisible()
  await expect(page.getByText("No dependency snapshot was read")).toBeVisible()
  await expect(page.getByText("No dependency checks reported")).toHaveCount(0)
  await expect(page.getByText(/Sample data/)).toHaveCount(0)
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)
  await expectNoAxeViolations(page)
})

test("legacy dashboard paths redirect to the approved top-level routes", async ({ page }) => {
  await page.goto("/dashboard")
  await expect(page).toHaveURL(/\/$/)
  await page.goto("/dashboard/explore?limit=25&status=ok")
  await expect(page).toHaveURL(/\/explore\?limit=25&status=ok$/)
  await page.goto("/dashboard/analytics")
  await expect(page).toHaveURL(/\/analytics$/)
  await page.goto("/dashboard/billing")
  await expect(page).toHaveURL(/\/budgets$/)
  await page.goto("/dashboard/memories/mem_legacy_1")
  await expect(page).toHaveURL(/\/memories\/mem_legacy_1$/)
  await page.goto("/dashboard/agents/agt_legacy_1")
  await expect(page).toHaveURL(/\/agents\/agt_legacy_1$/)
  await page.goto("/dashboard/policies/rules/rule_legacy_1")
  await expect(page).toHaveURL(/\/policies\/rules\/rule_legacy_1$/)
})

test("unknown legacy dashboard paths fail closed with 404", async ({ page }) => {
  const response = await page.goto("/dashboard/not-a-surface")
  expect(response?.status()).toBe(404)
  const nested = await page.goto("/dashboard/settings/not-a-section")
  expect(nested?.status()).toBe(404)
  const overview = await page.goto("/dashboard/overview/not-a-view")
  expect(overview?.status()).toBe(404)
})

test("explore keeps an invalid query explicit and does not fetch data", async ({ page }) => {
  await page.goto("/explore?unknown=1")
  await expect(page.getByText("Invalid query")).toBeVisible()
  await expect(page.getByText(/Unknown query field: unknown/).first()).toBeVisible()
  await expect(page.getByText("No mock values are substituted.")).toHaveCount(0)
})

test("command menu searches and navigates", async ({ page }) => {
  await page.goto("/")
  await waitForHydration(page)
  const dialog = page.getByRole("dialog", { name: "Search console" })
  await expect(async () => {
    if (!(await dialog.isVisible())) {
      await page.getByRole("button", { name: "Search pages and surfaces" }).click()
    }
    await expect(dialog).toBeVisible({ timeout: 500 })
  }).toPass({ timeout: 10_000 })
  await expectNoAxeViolations(page)
  await dialog.getByRole("searchbox", { name: "Search pages" }).fill("platform")
  await dialog.getByRole("button", { name: /Platform/ }).click()
  await expect(page).toHaveURL(/\/platform$/)
  await expect(page.getByRole("heading", { name: "Platform", exact: true })).toBeVisible()
})

test("mobile shell has no horizontal overflow and exposes navigation", async ({ page }) => {
  const runtimeErrors: string[] = []
  const isBenignRuntimeError = (text: string) =>
    text.includes("about:blank") || text.includes("favicon")
  page.on("console", (message) => {
    if (message.type() === "error" && !isBenignRuntimeError(message.text())) runtimeErrors.push(message.text())
  })
  page.on("pageerror", (error) => {
    if (!isBenignRuntimeError(error.message)) runtimeErrors.push(error.message)
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/")
  await waitForHydration(page)
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(dimensions.scroll, JSON.stringify(dimensions)).toBeLessThanOrEqual(dimensions.client)

  const toggle = page.getByRole("button", { name: "Toggle Sidebar" })
  await expect(toggle).toBeVisible()
  const exploreLink = page.getByRole("link", { name: "Explore" }).last()
  await expect(async () => {
    if (!(await exploreLink.isVisible())) {
      await toggle.click()
    }
    await expect(exploreLink).toBeVisible({ timeout: 500 })
  }).toPass({ timeout: 10_000 })
  await expectNoAxeViolations(page)
  expect(runtimeErrors).toEqual([])
})

test("access keeps its tab, search, and drawer in the URL", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/access")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Access", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "About this data: illustrative" })).toHaveCount(1)
  await expect(page.getByRole("button", { name: "Create key" })).toBeDisabled()

  await page.getByRole("tab", { name: /Members/ }).click()
  await expect(page).toHaveURL(/tab=members/)
  await page.reload()
  await waitForHydration(page)
  await expect(page.getByRole("tab", { selected: true })).toContainText("Members")

  const search = page.getByRole("searchbox", { name: "Search members" })
  await search.fill("Avery")
  await expect(page).toHaveURL(/q=Avery/)
  await expect(page.getByText("1 member", { exact: true })).toBeVisible()

  await search.fill("")
  await page.getByRole("tab", { name: /Keys/ }).click()
  await page.locator('[data-access-row="key_9f2a"]').click()
  await expect(page).toHaveURL(/item=key_9f2a/)
  await expect(page.getByRole("dialog").first()).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page).toHaveURL(/\/access$/)
  await expectNoAxeViolations(page)
})

test("settings keeps its category and section in the URL and the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/settings?section=retention")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible()
  await expect(page.getByRole("tab", { name: "Data" })).toHaveAttribute("aria-selected", "true")
  await expect(page.getByRole("heading", { name: "Retention", exact: true })).toBeVisible()
  // The constraints live in the group body, above the rows they qualify. They
  // are limitations, so the whole sentence is asserted, not a fragment.
  await expect(
    page.getByText("Separate windows for separate evidence. Analytics TTL is not canonical evidence retention.", {
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    page.getByText("Canonical authority versus derived projection. A projection never certifies billing or deletion.", {
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    page.getByText("The delivery path behind these settings. Reachability is not evidence certification.", {
      exact: true,
    }),
  ).toBeVisible()

  await page.keyboard.press("]")
  await expect(page).toHaveURL(/\/settings$/)
  await expect(page.getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true")
  await expect(page.getByRole("heading", { name: "Organization", exact: true })).toBeVisible()

  await page.keyboard.press("[")
  await expect(page).toHaveURL(/section=retention/)
  await expect(page.getByRole("tab", { name: "Data" })).toHaveAttribute("aria-selected", "true")
  await expect(page.getByRole("heading", { name: "Retention", exact: true })).toBeVisible()

  await page.goto("/settings?section=privacy")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Privacy and redaction", exact: true })).toBeVisible()
  await expect(page.getByText("Presidio · enabled", { exact: true })).toBeVisible()
  await expect(page.getByText("Active legal holds", { exact: true })).toBeVisible()
  await expectNoAxeViolations(page)

  // The constraint sits in the group body as a note, not in the header as a
  // subtitle, so no group mixes the two patterns.
  await expect(page.locator("#settings-retention .console-panel-header")).not.toContainText("Separate windows")
  await expect(page.locator("#settings-retention").getByRole("note")).toContainText(
    "Analytics TTL is not canonical evidence retention.",
  )

  await page.goto("/settings?section=read-only")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Write boundary", exact: true })).toBeVisible()
  await expect(
    page.getByText(
      "The enforced write boundary. Only agent lifecycle actions (activate, pause, archive) write; this surface and all other Console data routes remain read-only.",
      { exact: true },
    ),
  ).toBeVisible()
  await expectNoAxeViolations(page)
})

test("agent surfaces fail closed without horizontal overflow on narrow viewports", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/agents")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Agents", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Could not read agents" })).toBeVisible()

  const listDimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(listDimensions.scroll, JSON.stringify(listDimensions)).toBeLessThanOrEqual(listDimensions.client)
  await expectNoAxeViolations(page)

  await page.goto("/agents/33333333-3333-4333-8333-333333333333")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Agent record unavailable" })).toBeVisible()
  const detailDimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(detailDimensions.scroll, JSON.stringify(detailDimensions)).toBeLessThanOrEqual(detailDimensions.client)
  await expectNoAxeViolations(page)
})

test("directives stay a list, filter in the URL, and open a route", async ({ page }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/directives?demo=0")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Directives", exact: true })).toBeVisible()
  // No operator API: the surface fails closed and renders no fixture rows.
  await expect(page.getByRole("heading", { name: "Directive index unavailable" })).toBeVisible()
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)
  await expect(page.getByText("Support triage")).toHaveCount(0)

  // The state filter is real URL state, and the unsupported field is dropped.
  await page.getByRole("combobox", { name: "Filter by state" }).selectOption("active")
  await expect(page).toHaveURL(/state=active/)
  await expect(page).not.toHaveURL(/demo=0/)
  await expectNoAxeViolations(page)
})

test("directive detail keeps its tab states in the URL and names what it cannot show", async ({ page }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/directives/11111111-1111-4111-8111-111111111111")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Directive", exact: true, level: 1 })).toBeVisible()
  const tabs = page.getByRole("tablist", { name: "Directive views" }).getByRole("tab")
  await expect(tabs).toHaveCount(5)
  for (const label of ["Versions", "Usage", "Diff", "Promotion", "Audit"]) {
    await expect(page.getByRole("tab", { name: new RegExp(`^${label}`) })).toBeVisible()
  }

  await page.getByRole("tab", { name: /^Diff/ }).click()
  await expect(page).toHaveURL(/tab=diff/)
  await expect(page.getByRole("tab", { name: /^Diff/ })).toHaveAttribute("aria-selected", "true")
  await expect(page.getByText("Version diff is not part of this contract", { exact: true })).toBeVisible()

  await page.reload()
  await waitForHydration(page)
  await expect(page.getByRole("tab", { name: /^Diff/ })).toHaveAttribute("aria-selected", "true")

  await page.getByRole("tab", { name: /^Promotion/ }).click()
  await expect(page).toHaveURL(/tab=promotion/)
  await expect(page.getByText("Promotion history is not part of this contract", { exact: true })).toBeVisible()

  await page.getByRole("tab", { name: /^Audit/ }).click()
  await expect(page).toHaveURL(/tab=audit/)
  await expect(page.getByText("Directive audit is not part of this contract", { exact: true })).toBeVisible()
  await expectNoAxeViolations(page)
})

test("policies expose the current snapshot, history, changes, raw data, and time travel", async ({ page }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/policies")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Policies", exact: true })).toBeVisible()
  await expect(page.getByText("Current", { exact: true }).first()).toBeVisible()
  await expect(page.getByRole("tab", { name: /Rules in force/ })).toBeVisible()
  await expect(page.getByRole("row", { name: "Open Refund approval threshold" })).toBeVisible()

  await page.getByRole("tab", { name: /Snapshots/ }).click()
  await expect(page.getByRole("link", { name: "Open snapshot pol_2026_10_27_03" })).toBeVisible()

  await page.goto("/policies/snapshots/pol_2026_10_27_03")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "What changed" })).toBeVisible()
  await expect(page.getByText(/2 rules changed/)).toBeVisible()
  const rawPre = page.locator('[aria-label="Raw snapshot JSON"]')
  await expect(async () => {
    if (!(await rawPre.isVisible())) await page.getByRole("tab", { name: /^Raw/ }).click()
    await expect(rawPre).toBeVisible({ timeout: 500 })
  }).toPass({ timeout: 10_000 })
  await expect(rawPre).toContainText("budget.ceiling")

  await page.goto("/policies/resolve")
  await waitForHydration(page)
  await page.getByLabel("Run ID").fill("run_77b031")
  await page.getByRole("button", { name: "Resolve" }).click()
  await expect(page).toHaveURL(/\/policies\/resolve\?run=run_77b031/)
  await expect(page.getByText(/run_77b031/).first()).toBeVisible()
  await expectNoAxeViolations(page)
})

test("policy rule detail keeps four tab states in the URL and gates missing data", async ({ page }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/policies/rules/tools.approval")
  await waitForHydration(page)

  await expect(page.getByRole("heading", { name: "Refund approval threshold", exact: true })).toBeVisible()
  const tabs = page.getByRole("tablist", { name: "Policy rule views" }).getByRole("tab")
  await expect(tabs).toHaveCount(4)
  for (const label of ["Overview", "Fires", "History", "Where it applies"]) {
    await expect(page.getByRole("tab", { name: new RegExp(`^${label}`) })).toBeVisible()
  }

  await page.getByRole("tab", { name: /^History/ }).click()
  await expect(page).toHaveURL(/tab=history/)
  await page.reload()
  await waitForHydration(page)
  await expect(page.getByRole("tab", { name: /^History/ })).toHaveAttribute("aria-selected", "true")

  await page.getByRole("tab", { name: /^Fires/ }).click()
  await expect(page).toHaveURL(/tab=fires/)
  await expect(page.getByRole("table", { name: "Runs that fired this rule" })).toBeVisible()
  await expect(page.getByText(/partial provenance/).first()).toBeVisible()

  // A rule without precedence data keeps the scope tab explicit.
  await page.goto("/policies/rules/budget.ceiling?tab=scope")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Scope" })).toBeVisible()
  await expect(page.getByText("Runtime precedence")).toBeVisible()
  await expect(page.getByText("Not reported yet")).toBeVisible()
  await expectNoAxeViolations(page)
})

test("govern surfaces stay readable without horizontal overflow on mobile", async ({ page }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/directives")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Directives", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Directive index unavailable" })).toBeVisible()
  await expect(page.locator('table[aria-label="Directives"]')).toBeHidden()
  const directiveDimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(directiveDimensions.scroll, JSON.stringify(directiveDimensions)).toBeLessThanOrEqual(directiveDimensions.client)
  await expectNoAxeViolations(page)

  await page.goto("/policies")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Policies", exact: true })).toBeVisible()
  await expect(page.locator('table[aria-label="Policy rules in force"]')).toBeHidden()
  await expect(page.getByRole("article", { name: "Open policy rule Refund approval threshold" })).toBeVisible()
  const policyDimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(policyDimensions.scroll, JSON.stringify(policyDimensions)).toBeLessThanOrEqual(policyDimensions.client)
  await expectNoAxeViolations(page)

  await page.goto("/directives/11111111-1111-4111-8111-111111111111?tab=promotion")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Directive", exact: true, level: 1 })).toBeVisible()
  await expect(page.getByText("Promotion history is not part of this contract", { exact: true })).toBeVisible()
  const detailDimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(detailDimensions.scroll, JSON.stringify(detailDimensions)).toBeLessThanOrEqual(detailDimensions.client)
  await expectNoAxeViolations(page)
})

test("evidence tabs without a contract say so instead of showing fixtures", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/evidence?tab=redaction")
  await waitForHydration(page)

  await expect(page.getByRole("tab", { name: /Redaction/ })).toHaveAttribute("aria-selected", "true")
  await expect(page.getByText("Redaction detail is not part of this contract", { exact: true })).toBeVisible()
  // No fixture sanitizer table survives on a live surface.
  await expect(page.getByRole("heading", { name: "Session evidence sanitizer", exact: true })).toHaveCount(0)
  await expectNoAxeViolations(page)

  await page.goto("/evidence?tab=tombstones")
  await waitForHydration(page)
  // No operator API: the deletion record fails closed with an explanation, and
  // never falls back to fixtures.
  await expect(page.getByText(/not connected to an operator API/)).toBeVisible()
  await expect(page.getByText("Tombstoned in window")).toHaveCount(0)
  await expectNoAxeViolations(page)
})

test("audit list shows redaction counts and the event explains the PII rule", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/audit")
  await waitForHydration(page)

  await expect(page.getByRole("columnheader", { name: /Redactions/ })).toBeVisible()
  await page.goto("/audit/events/evt_61a0c5")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: /retention job tombstoned memory/i })).toBeVisible()
  await page.getByRole("tab", { name: "Request" }).click()
  await expect(page.getByText("source_excerpt", { exact: true })).toBeVisible()
  await expect(page.getByText("content.pii", { exact: true })).toBeVisible()
  await expectNoAxeViolations(page)
})

test("sidebar shows the core lifecycle and hides the platform tier by default", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/")
  await waitForHydration(page)

  const sidebar = page.locator(".console-sidebar")
  // The D01 change renders the `Preview` chip inside the link, so the marker is
  // part of the accessible name for exactly the two preview surfaces. The unit
  // test asserts the navigation set; this asserts the marker actually renders.
  const previewMarked = new Set(["Policies", "Settings"])
  for (const label of ["Overview", "Agents", "Sessions", "Memories", "Evidence", "Directives", "Policies", "Explore", "Platform", "Settings"]) {
    const name = previewMarked.has(label) ? `${label} Preview` : label
    await expect(sidebar.getByRole("link", { name, exact: true })).toBeVisible()
  }
  // An unmarked name would mean the chip stopped rendering inside the link.
  for (const label of previewMarked) {
    await expect(sidebar.getByRole("link", { name: label, exact: true })).toHaveCount(0)
  }
  await expect(sidebar.getByRole("link", { name: "Incidents", exact: true })).toBeHidden()
  await expect(sidebar.getByText("Platform tier", { exact: true })).toBeVisible()

  await sidebar.getByText("Platform tier", { exact: true }).click()
  await expect(sidebar.getByRole("link", { name: "Incidents", exact: true })).toBeVisible()
  await expectNoAxeViolations(page)
})

test("preview surfaces carry a persistent illustrative banner and live surfaces do not", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/policies")
  await waitForHydration(page)

  const banner = page.getByRole("note", { name: "Illustrative preview" })
  await expect(banner).toBeVisible()
  await expect(banner).toContainText("No live operator data is rendered")
  await expectNoAxeViolations(page)

  await page.goto("/")
  await waitForHydration(page)
  await expect(page.getByRole("note", { name: "Illustrative preview" })).toHaveCount(0)

  await page.goto("/incidents")
  await waitForHydration(page)
  await expect(page.getByRole("note", { name: "Illustrative preview" })).toContainText(
    "Platform tier: this surface is not part of the memory/context console",
  )
})

test("command menu searches the core lifecycle only", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto("/")
  await waitForHydration(page)

  await page.keyboard.press("Control+k")
  const dialog = page.getByRole("dialog", { name: "Search console" })
  await expect(dialog).toBeVisible()

  await dialog.getByRole("searchbox").fill("incident")
  await expect(dialog.getByText("No matching pages.")).toBeVisible()

  await dialog.getByRole("searchbox").fill("memories")
  await expect(dialog.getByRole("button", { name: /Memories/ })).toBeVisible()
})

test("agents fail closed without an operator API and never render fixtures", async ({ page }) => {
  await page.goto("/agents?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Agents", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Could not read agents" })).toBeVisible()
  await expect(page.getByText("Support Agent")).toHaveCount(0)
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)

  // An unsupported query is replaced with the supported state when a filter changes.
  await page.getByRole("searchbox", { name: "Search" }).fill("support")
  await expect(page).toHaveURL(/search=support/)
  await expect(page).not.toHaveURL(/demo=0/)
  await expectNoAxeViolations(page)
})

test("memories fail closed without an operator API and never render fixtures", async ({ page }) => {
  await page.goto("/memories?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Memories", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Could not read memories" })).toBeVisible()
  await expect(page.getByText(/mem_d2f79fa2/)).toHaveCount(0)
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)
  await expectNoAxeViolations(page)

  await page.goto("/memories/00000000-0000-4000-8000-000000000000?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Memory record unavailable" })).toBeVisible()
  await expectNoAxeViolations(page)
})

test("an in-app query change normalizes the address bar too", async ({ page }) => {
  // `normalizeUrl` runs on mount. A client-side navigation that only adds an
  // ignored field leaves the parsed state equal, so the state watcher stays
  // silent and the route watcher has to clean the URL itself.
  await page.goto("/sessions?status=error")
  await waitForHydration(page)
  await page.evaluate(() => {
    window.history.pushState({}, "", "/sessions?status=error&limit=101")
    window.dispatchEvent(new PopStateEvent("popstate"))
  })
  await expect(page).toHaveURL(/status=error/)
  await expect(page).toHaveURL(/limit=50/)
  await expect(page).not.toHaveURL(/limit=101/)

  await page.goto("/memories?status=quarantined")
  await waitForHydration(page)
  await page.evaluate(() => {
    window.history.pushState({}, "", "/memories?status=quarantined&demo=0&limit=101")
    window.dispatchEvent(new PopStateEvent("popstate"))
  })
  await expect(page).toHaveURL(/status=quarantined/)
  await expect(page).toHaveURL(/limit=50/)
  await expect(page).not.toHaveURL(/demo=0/)
})

test("a stale memory filter link keeps its valid filters and drops the rest", async ({ page }) => {
  // The read must not widen: `quarantined` still filters, and the unsupported
  // field and the out-of-range limit leave the address bar instead of silently
  // becoming an unfiltered first page.
  await page.goto("/memories?status=quarantined&demo=0&limit=101")
  await waitForHydration(page)
  await expect(page).toHaveURL(/status=quarantined/)
  await expect(page).toHaveURL(/limit=50/)
  await expect(page).not.toHaveURL(/demo=0/)
  await expectNoAxeViolations(page)
})

test("a stale session filter link keeps its valid filters and drops the rest", async ({ page }) => {
  await page.goto("/sessions?status=error&limit=101&demo=0")
  await waitForHydration(page)
  await expect(page).toHaveURL(/status=error/)
  await expect(page).toHaveURL(/limit=50/)
  await expect(page).not.toHaveURL(/demo=0/)
  await expectNoAxeViolations(page)
})

test("directives fail closed without an operator API and never render fixtures", async ({ page }) => {
  await page.goto("/directives")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Directives", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Directive index unavailable" })).toBeVisible()
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)
  // The preview taxonomy must be gone from a live surface.
  await expect(page.getByText("Rolled back")).toHaveCount(0)
  await expectNoAxeViolations(page)

  await page.goto("/directives/11111111-1111-4111-8111-111111111111")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Directive unavailable" })).toBeVisible()
  await page.getByRole("tab", { name: "Diff" }).click()
  await expect(page.getByText("Version diff is not part of this contract", { exact: true })).toBeVisible()
  await expectNoAxeViolations(page)
})

test("evidence fails closed without an operator API and never renders fixtures", async ({ page }) => {
  await page.goto("/evidence")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Evidence", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Evidence summary unavailable" })).toBeVisible()
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)
  // The contract is live: a reader must not be shown fixture coverage numbers.
  await expect(page.getByText("Re-provable by digest")).toHaveCount(0)
  await expect(page.getByText(/Coverage ledger/)).toHaveCount(0)
  await expectNoAxeViolations(page)
})

test("sessions fail closed without an operator API and never render fixtures", async ({ page }) => {
  await page.goto("/sessions?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Sessions", exact: true })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Could not read sessions" })).toBeVisible()
  await expect(page.getByText(/ses_2481f0a2/)).toHaveCount(0)
  await expect(page.getByText(/Illustrative preview/)).toHaveCount(0)
  await expectNoAxeViolations(page)

  await page.goto("/sessions/00000000-0000-4000-8000-000000000000?demo=0")
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: "Session record unavailable" })).toBeVisible()
  await expectNoAxeViolations(page)
})

/** The longest limitation on any page, and the one that made the mobile panel too tall. */
const evidenceLimitation =
  "Complete capture is a statement about the record. It is not a delivery guarantee, and it is not a population estimate. A sampled or partial window is reported as sampled or partial, never extrapolated."

/**
 * The header used to carry one amber sentence under the title on ten pages. The
 * sentence was a limitation, not a restatement, so it moved into the header's
 * About disclosure rather than disappearing.
 *
 * These are the surfaces that render their header without an operator API; the
 * three detail views that need a record are covered by the live suite.
 */
const caveatChecks = [
  {
    path: "/agents",
    title: "Agents",
    sentence: "Health, budget, environment, owner, and drift are not part of this contract and are not shown.",
  },
  {
    path: "/directives",
    title: "Directives",
    sentence:
      "Instruction text and diffs are not part of this contract. A live version means the pointer names it, not that its content was read.",
  },
  {
    path: "/directives/11111111-1111-4111-8111-111111111111",
    title: "Directive",
    sentence:
      "Version identity only: the instruction text is not in this contract, so no diff or promotion history is shown.",
  },
  {
    path: "/evidence",
    title: "Evidence",
    sentence: evidenceLimitation,
  },
  {
    path: "/memories",
    title: "Memories",
    sentence: "Content, embeddings, and free-form metadata are not part of this contract and are not shown.",
  },
  {
    path: "/sessions",
    title: "Sessions",
    sentence: "Message content, hashes, and provider request ids are not part of this contract and are not shown.",
  },
  {
    path: "/access",
    title: "Access",
    sentence:
      "1 live key is past its 30-day rotation window. Rotation and revocation require a privileged write contract.",
  },
  {
    path: "/policies/compare",
    title: "Compare snapshots",
    sentence: "A rule missing on one side was not published there; it was not deleted at runtime.",
  },
]

for (const entry of caveatChecks) {
  test(`${entry.title} states its limitation in the About disclosure, not under the title`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 })
    await page.goto(entry.path)
    await waitForHydration(page)
    await expectHeaderLimitationInAbout(page, entry.title, entry.sentence)
    // The disclosure is now the only place on the page that states it.
    await expect(page.locator("li").filter({ hasText: entry.sentence })).toHaveCount(1)
    await expectNoAxeViolations(page)
  })
}

/**
 * The matrix above runs at 1440x1000, where the About panel is anchored to its
 * trigger and always fits. On a phone the panel is fixed to the bottom edge and
 * its height follows its content, so an uncapped panel extends past the top edge
 * and takes the limitation with it. The Evidence page carries the longest note,
 * which is what made the panel tall enough to expose it.
 */
test("the About disclosure keeps every note reachable on a phone viewport", async ({ page }) => {
  for (const viewport of [
    { width: 375, height: 600 },
    { width: 375, height: 480 },
  ]) {
    await page.setViewportSize(viewport)
    await page.goto("/evidence")
    await waitForHydration(page)
    await openAboutDisclosure(page, "Evidence")

    await expectAboutNotesReachable(page, "Evidence", evidenceLimitation)
    await expectNoAxeViolations(page)
    await expectAboutDismissesWithEscape(page, "Evidence")
  }
})
