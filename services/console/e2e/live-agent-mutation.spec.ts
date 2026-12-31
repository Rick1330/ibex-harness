import { expect, test } from "@playwright/test"
import {
  FIXTURE_TOTP_CODE,
  ORG_A,
  ORG_B,
  consoleOrigin,
  resetStandIn,
  sessionCookies,
  signIn,
  standInAudit,
  standInRequests,
  waitForHydration,
} from "./journeys"

/**
 * P0-05 Console agent lifecycle mutation journey.
 *
 * Runs against the loopback stand-in in `e2e/live-stack.mjs`: org A owner signs
 * in through the Console, then exercises the three lifecycle actions with a
 * step-up code through the real Nuxt BFF. The stand-in enforces session + CSRF
 * + origin + single-use action-bound step-up + tenant lookup, and records
 * request metadata without the code, proof, or PAT.
 */

const API_ORIGIN = "https://127.0.0.1:3283"

test("agent lifecycle actions require a valid step-up code and update the detail status", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000)
  await resetStandIn(request)
  await signIn(page, ORG_A.pat)

  await page.goto(`/agents/${ORG_A.agentId}`)
  await waitForHydration(page)
  await expect(page.getByRole("heading", { name: ORG_A.agentName, exact: true })).toBeVisible()
  await expect(page.locator("[data-agent-status]")).toHaveText("Active")

  // The agent header's About popover names this surface's write contract.
  await page.locator("summary", { hasText: "About this data" }).click()
  await expect(page.getByText(/Lifecycle mutations \(activate, pause, archive\)/)).toBeVisible()
  await page.keyboard.press("Escape")

  // Active offers pause and archive, not activate.
  await expect(page.getByRole("button", { name: "Pause Support Agent", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Archive Support Agent", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Activate Support Agent", exact: true })).toHaveCount(0)

  // Wrong code: error shown, code cleared, no status change, no mutation call.
  await page.getByRole("button", { name: "Pause Support Agent", exact: true }).click()
  const pauseDialog = page.getByRole("dialog", { name: "Pause Support Agent", exact: true })
  await expect(pauseDialog).toBeVisible()
  const codeInput = pauseDialog.getByLabel("6-digit authentication code")
  await codeInput.fill("000000")
  await pauseDialog.getByRole("button", { name: "Pause agent", exact: true }).click()
  await expect(pauseDialog.getByRole("alert")).toContainText(
    "That authentication code was not accepted",
  )
  await expect(codeInput).toHaveValue("")
  await expect(codeInput).toBeEnabled()
  await expect(codeInput).toBeFocused()
  await expect(page.locator("[data-agent-status]")).toHaveText("Active")

  const afterWrongCode = await standInRequests(request)
  expect(
    afterWrongCode.some(
      (entry) =>
        entry.method === "POST" &&
        entry.path === `/v1/operator/agents/${ORG_A.agentId}/pause`,
    ),
  ).toBe(false)
  expect((await standInAudit(request)).length).toBe(0)

  // Valid code: dialog closes, status and actions update, live announcement fires.
  await codeInput.fill(FIXTURE_TOTP_CODE)
  await pauseDialog.getByRole("button", { name: "Pause agent", exact: true }).click()
  await expect(pauseDialog).toBeHidden()
  await expect(page.locator("[data-agent-status]")).toHaveText("Paused")
  await expect(page.getByText("Agent status updated to paused.", { exact: true })).toBeAttached()
  await expect(page.getByRole("button", { name: "Activate Support Agent", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Pause Support Agent", exact: true })).toHaveCount(0)

  // Activate from paused.
  await page.getByRole("button", { name: "Activate Support Agent", exact: true }).click()
  const activateDialog = page.getByRole("dialog", { name: "Activate Support Agent", exact: true })
  await activateDialog.getByLabel("6-digit authentication code").fill(FIXTURE_TOTP_CODE)
  await activateDialog.getByRole("button", { name: "Activate agent", exact: true }).click()
  await expect(activateDialog).toBeHidden()
  await expect(page.locator("[data-agent-status]")).toHaveText("Active")
  await expect(page.getByText("Agent status updated to active.", { exact: true })).toBeAttached()

  // Archive confirmation mentions revocation; Cancel sends no request.
  await page.getByRole("button", { name: "Archive Support Agent", exact: true }).click()
  const archiveDialog = page.getByRole("dialog", { name: "Archive Support Agent", exact: true })
  await expect(archiveDialog).toBeVisible()
  await expect(archiveDialog).toContainText("status becomes archived")
  await expect(archiveDialog).toContainText("agent-bound tokens are revoked")
  await expect(archiveDialog).toContainText("does not restore revoked tokens")
  const beforeCancel = (await standInRequests(request)).length
  await archiveDialog.getByRole("button", { name: "Cancel", exact: true }).click()
  await expect(archiveDialog).toBeHidden()
  await page.waitForTimeout(200)
  const afterCancel = await standInRequests(request)
  expect(afterCancel.length).toBe(beforeCancel)
  await expect(page.locator("[data-agent-status]")).toHaveText("Active")

  // Confirm archive.
  await page.getByRole("button", { name: "Archive Support Agent", exact: true }).click()
  await archiveDialog.getByLabel("6-digit authentication code").fill(FIXTURE_TOTP_CODE)
  await archiveDialog.getByRole("button", { name: "Archive agent", exact: true }).click()
  await expect(archiveDialog).toBeHidden()
  await expect(page.locator("[data-agent-status]")).toHaveText("Archived")
  await expect(page.getByText("Agent status updated to archived.", { exact: true })).toBeAttached()
  await expect(page.getByRole("button", { name: "Activate Support Agent", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Archive Support Agent", exact: true })).toHaveCount(0)

  // Audit records one event per applied mutation.
  const audit = await standInAudit(request)
  expect(audit.map((event) => event.action)).toEqual(["pause", "activate", "archive"])
  expect(audit.map((event) => event.status_after)).toEqual(["paused", "active", "archived"])

  // Upstream request evidence: mutations carry access + CSRF cookies only, the
  // step-up header, no Authorization/PAT, and no code or proof in the path.
  const all = await standInRequests(request)
  const mutations = all.filter(
    (entry) => entry.method === "POST" && entry.path.startsWith(`/v1/operator/agents/${ORG_A.agentId}/`),
  )
  expect(mutations.length).toBe(3)
  for (const entry of mutations) {
    expect(entry.cookieNames, entry.path).toEqual(["ibex_session", "ibex_csrf"])
    expect(entry.hasCsrfHeader, entry.path).toBe(true)
    expect(entry.hasStepUp, entry.path).toBe(true)
    expect(entry.hasAuthorization, entry.path).toBe(false)
    expect(entry.path).not.toContain(FIXTURE_TOTP_CODE)
    expect(entry.path).not.toMatch(/stepup-/)
  }
  const stepUps = all.filter((entry) => entry.path === "/v1/auth/step-up/session")
  expect(stepUps.length).toBeGreaterThan(0)
  for (const entry of stepUps) {
    expect(entry.cookieNames, entry.path).toEqual(["ibex_session", "ibex_csrf"])
    expect(entry.hasCsrfHeader, entry.path).toBe(true)
    expect(entry.hasAuthorization, entry.path).toBe(false)
    expect(entry.origin, entry.path).toBe(consoleOrigin)
    expect(entry.path).not.toContain(FIXTURE_TOTP_CODE)
  }

  // The code never reaches the URL or browser storage.
  expect(page.url()).not.toContain(FIXTURE_TOTP_CODE)
  const storage = await page.evaluate(() => {
    const dump = (store: Storage) =>
      Array.from({ length: store.length }, (_, index) => {
        const key = store.key(index)
        return key ? `${key}=${store.getItem(key)}` : ""
      }).join("\n")
    return `${dump(localStorage)}\n${dump(sessionStorage)}`
  })
  expect(storage).not.toContain(FIXTURE_TOTP_CODE)
})

test("org A's session cannot mutate org B's agent through the BFF", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000)
  await resetStandIn(request)
  await signIn(page, ORG_A.pat)
  const session = await sessionCookies(page.context())

  const response = await page.request.post(
    `/api/operator/agents/${ORG_B.agentId}/pause`,
    {
      headers: {
        "x-csrf-token": session.csrf,
        origin: consoleOrigin,
        referer: `${consoleOrigin}/agents/${ORG_A.agentId}`,
      },
      data: { code: FIXTURE_TOTP_CODE },
      failOnStatusCode: false,
    },
  )
  expect(response.status()).toBe(404)
  const body = await response.text()
  expect(body).toContain("NOT_FOUND")
  expect(body).not.toContain(ORG_B.agentName)
  expect(body).not.toContain(ORG_B.agentSlug)

  // The upstream answered 404 for org A's session on org B's agent id, and no
  // audit event was recorded for org B.
  const entries = await standInRequests(request)
  expect(
    entries.some(
      (entry) =>
        entry.path === `/v1/operator/agents/${ORG_B.agentId}/pause` &&
        entry.org === "a" &&
        entry.status === 404,
    ),
  ).toBe(true)
  const audit = await standInAudit(request)
  expect(audit.some((event) => event.agent_id === ORG_B.agentId)).toBe(false)
  expect(
    await page.request.get(`${API_ORIGIN}/__test/requests`).then((r) => r.ok()),
  ).toBe(true)
})
