import { existsSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, type BrowserContext, type Page } from "@playwright/test"

/**
 * Shared plumbing for the real-stack Console journeys.
 *
 * `real-tenant-journey.spec.ts` and `real-clean-browser-journey.spec.ts` both run
 * against `e2e/real-stack.mjs`: PostgreSQL, AuthService, the Python API over
 * TLS, the Nuxt Console and its Nitro BFF over TLS. Everything here is harness
 * code — state reading, the PAT fill, sign-in, cookie reads and request
 * backpressure. The only app assertion that lives here is the login relay check,
 * which both journeys make identically.
 *
 * The PAT is read from the 0600 file the launcher's bootstrap wrote. It is never
 * logged, asserted against, or written into a test artefact. Cookie values are
 * returned to callers, never printed by an assertion here: callers compare them
 * as booleans so a failure report cannot carry a session token.
 */

/** Origin the real stack listens on, served by `e2e/playwright.real.config.ts`. */
export const BASE_URL = "https://127.0.0.1:3284"

export const ACCESS_COOKIE = "ibex_session"
export const REFRESH_COOKIE = "ibex_refresh"
export const CSRF_COOKIE = "ibex_csrf"

export type TenantState = {
  key: string
  name: string
  slug: string
  orgId: string
  userId: string
  agentId: string
  agentName: string
  agentSlug: string
  memoryId: string
  sessionId: string
  sessionExternalId: string
  patFile: string
}

export type StackState = {
  baseURL: string
  tenants: TenantState[]
  services: Record<string, string>
  skipped: string[]
}

export function readStackState(): StackState {
  const directory = process.env.IBEX_REAL_STATE_DIR
  if (!directory) {
    throw new Error("IBEX_REAL_STATE_DIR is not set; run via e2e/playwright.real.config.ts")
  }
  const path = join(directory, "state.json")
  if (!existsSync(path)) {
    throw new Error(`the real stack did not publish ${path}; the launcher failed before readiness`)
  }
  return JSON.parse(readFileSync(path, "utf8")) as StackState
}

export function readPat(tenant: TenantState): string {
  const pat = readFileSync(tenant.patFile, "utf8").trim()
  expect(pat.length, `${tenant.key} PAT is present`).toBeGreaterThanOrEqual(8)
  expect(pat.startsWith("ibex_pat_"), `${tenant.key} PAT is a real bootstrap PAT`).toBe(true)
  return pat
}

export async function waitForVue(page: Page): Promise<void> {
  await page.waitForFunction(() => {
    const root = document.querySelector("#__nuxt") as (HTMLElement & { __vue_app__?: unknown }) | null
    return Boolean(root?.__vue_app__)
  })
}

export async function waitForHydration(page: Page): Promise<void> {
  await waitForVue(page)
  await page.locator('[data-console-hydrated="true"]').waitFor({ state: "attached" })
}

/**
 * Read one cookie's value from the context's jar.
 *
 * The value is returned to the caller, never asserted inside an `expect`: a
 * failed value assertion prints what it received, and these cookies carry real
 * session and CSRF tokens. Callers compare values as booleans instead.
 */
export async function cookieValue(
  context: BrowserContext,
  name: string,
  url = BASE_URL,
): Promise<string | undefined> {
  const cookies = await context.cookies(url)
  return cookies.find((candidate) => candidate.name === name)?.value
}

/** The full cookie record, for flag assertions. Throws when the cookie is absent. */
export async function requireCookie(context: BrowserContext, name: string, url = BASE_URL) {
  const cookies = await context.cookies(url)
  const match = cookies.find((candidate) => candidate.name === name)
  if (!match) throw new Error(`the browser holds no ${name} cookie`)
  return match
}

/**
 * Return `value`, or throw `message`.
 *
 * The message is a fixed label chosen by the caller, never the value, so a
 * `requiredString` failure cannot print a token.
 */
export function requiredString(value: string | undefined, message: string): string {
  if (value === undefined || value.length === 0) throw new Error(message)
  return value
}

/**
 * Fill the PAT through the real login form.
 *
 * Playwright's `fill()` error log can echo the value it was given, and that value
 * is a real bootstrap PAT. Catch the failure and rethrow an error that names only
 * the selector and the reason, with every occurrence of the PAT removed, so a
 * timeout or a non-editable field cannot print the secret. Attaching the caught
 * error as `cause` would put the echoed PAT back into the failure report, so the
 * rethrow intentionally drops it. The suppression is this one line, not the file.
 */
export async function fillPat(page: Page, pat: string): Promise<void> {
  const field = page.getByLabel("Personal access token")
  await expect(field).toHaveAttribute("type", "password")
  try {
    await field.fill(pat)
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error)
    const safeReason = reason.split(pat).join("<redacted PAT>")
    // eslint-disable-next-line preserve-caught-error -- a cause would leak the PAT
    throw new Error(`could not fill the "Personal access token" field: ${safeReason}`)
  }
}

/**
 * Sign in through the Console's own login page with this organisation's PAT.
 *
 * Both journeys need the same login: the real form, the BFF relay's 200, and the
 * org binding the API put in the login body. Waiting for the response before the
 * click keeps a rejected PAT a crisp status assertion instead of a navigation
 * timeout. Tracing is disabled in `playwright.real.config.ts` because the login
 * request body carries a real bootstrap PAT.
 */
export async function signIn(page: Page, tenant: TenantState, pat: string): Promise<string[]> {
  await page.goto("/login")
  await waitForVue(page)
  await expect(page.getByRole("heading", { name: "Sign in to IBEX Console" })).toBeVisible()

  await fillPat(page, pat)

  const loginResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/operator/session/login",
  )
  await page.getByRole("button", { name: "Sign in", exact: true }).click()

  const response = await loginResponse
  expect(response.status(), "the BFF login relay succeeds").toBe(200)
  const payload = (await response.json()) as { org_id?: string }
  // The real PAT resolved to this organisation in AuthService, not a fixture.
  expect(payload.org_id, "the session is bound to this tenant's org").toBe(tenant.orgId)

  await page.waitForURL((url) => url.pathname === "/")
  await waitForHydration(page)

  // Return the login response's own `Set-Cookie` headers. A later page load can
  // silently rotate a missing access cookie through the refresh cookie, so the
  // jar alone cannot prove login set it; callers assert on this response instead.
  const setCookies = await response.headersArray()
  return setCookies
    .filter((header) => header.name.toLowerCase() === "set-cookie")
    .map((header) => header.value)
}

/**
 * Cap in-flight module requests per browser context.
 *
 * The Console runs under `nuxt dev`, which serves the module graph unbundled: a
 * single full-page load issues hundreds of `/_nuxt/**` requests, and each journey
 * repeats that across multiple contexts and many full loads. Chromium rejects
 * the burst with `net::ERR_INSUFFICIENT_RESOURCES`, which aborts hydration and
 * makes a journey fail for a reason unrelated to any assertion.
 *
 * Proxying those module requests through the test process with a concurrency cap
 * keeps Chromium's network stack out of the burst; the bytes served, the URLs
 * and every assertion are unchanged. This is harness backpressure only.
 */
export async function capModuleRequests(context: BrowserContext, max = 24): Promise<void> {
  let active = 0
  const waiting: Array<() => void> = []
  await context.route("**/_nuxt/**", async (route) => {
    if (active >= max) await new Promise<void>((resolve) => waiting.push(resolve))
    active += 1
    try {
      const response = await route.fetch()
      await route.fulfill({ response })
    } catch {
      // A navigation can cancel an in-flight module request while `fetch()` is
      // pending; Playwright then considers the route already handled and a
      // second abort throws. The request is gone either way, so the abort is
      // best effort and must not fail the journey.
      await route.abort().catch(() => undefined)
    } finally {
      active -= 1
      waiting.shift()?.()
    }
  })
}
