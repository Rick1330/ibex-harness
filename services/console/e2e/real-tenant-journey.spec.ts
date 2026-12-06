import { existsSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test"

/**
 * Two real organisations through the real Console, BFF, Python API, AuthService
 * and PostgreSQL. There is no synthetic upstream and no fixture record: each PAT
 * is the one AuthService stored at bootstrap, each record is a row in
 * PostgreSQL, and every read crosses the browser -> Nitro BFF -> API hop.
 *
 * Real and running: PostgreSQL, AuthService (HTTP + gRPC), the Python API,
 * the Nuxt Console and its BFF, and this Chromium.
 * Skipped: TEI/embeddings, the memory service, workers, ClickHouse. The
 * operator metadata reads asserted here do not use them.
 *
 * AuthService is real and validates every PAT over gRPC. Because the stack runs
 * with IBEX_ENV=development, the API then mints the operator session with its
 * provisional HMAC path (services/api/app/routers/session.py) and verifies that
 * token on each read. Staging and production delegate issuance and verification
 * to AuthService; this journey proves real PAT authentication, real tenant rows
 * and the real BFF refusal, not the Auth-owned RS256 session path.
 *
 * P2-07 stays open. This proves two provisioned organisations and the real
 * cross-tenant refusal on this reduced stack; it is not the full hosted stack,
 * and it does not replace the API's RLS/integration suites.
 *
 * The PATs are read from the 0600 files the launcher's bootstrap wrote. They
 * are never logged, asserted against, or written into a test artefact.
 */

type TenantState = {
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

type StackState = {
  baseURL: string
  tenants: TenantState[]
  services: Record<string, string>
  skipped: string[]
}

type Surface = "agents" | "memories" | "sessions"
type Session = { context: BrowserContext; page: Page }

const BASE_URL = "https://127.0.0.1:3284"

function readStackState(): StackState {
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

function readPat(tenant: TenantState): string {
  const pat = readFileSync(tenant.patFile, "utf8").trim()
  expect(pat.length, `${tenant.key} PAT is present`).toBeGreaterThanOrEqual(8)
  expect(pat.startsWith("ibex_pat_"), `${tenant.key} PAT is a real bootstrap PAT`).toBe(true)
  return pat
}

async function waitForVue(page: Page): Promise<void> {
  await page.waitForFunction(() => {
    const root = document.querySelector("#__nuxt") as (HTMLElement & { __vue_app__?: unknown }) | null
    return Boolean(root?.__vue_app__)
  })
}

async function waitForHydration(page: Page): Promise<void> {
  await waitForVue(page)
  await page.locator('[data-console-hydrated="true"]').waitFor({ state: "attached" })
}

/** Sign in through the Console's own login page with this organisation's PAT. */
async function signIn(page: Page, tenant: TenantState, pat: string): Promise<void> {
  await page.goto("/login")
  await waitForVue(page)
  await expect(page.getByRole("heading", { name: "Sign in to IBEX Console" })).toBeVisible()

  // Tracing is disabled in playwright.real.config.ts because the login request
  // body carries a real bootstrap PAT; the password field type is a UI contract
  // check here, not a trace-redaction guarantee.
  const patField = page.getByLabel("Personal access token")
  await expect(patField).toHaveAttribute("type", "password")

  // Playwright's fill() error log can echo the value it was given, and that value
  // is a real bootstrap PAT. Catch the failure and rethrow an error that names
  // only the selector and the reason, with every occurrence of the PAT removed,
  // so a timeout or a non-editable field cannot print the secret.
  try {
    await patField.fill(pat)
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error)
    const safeReason = reason.split(pat).join("<redacted PAT>")
    // Attaching the caught error as `cause` would put the PAT that fill()
    // echoed back into the failure report, so this rethrow intentionally drops
    // it. Suppress the rule on this one line, not across the file.
    // eslint-disable-next-line preserve-caught-error -- a cause would leak the PAT
    throw new Error(`could not fill the "Personal access token" field: ${safeReason}`)
  }
  const loginResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/operator/session/login",
  )
  await page.getByRole("button", { name: "Sign in", exact: true }).click()

  const response = await loginResponse
  expect(response.status(), `${tenant.key} BFF login`).toBe(200)
  const payload = (await response.json()) as { org_id?: string }
  // The real PAT resolved to this organisation in AuthService, not a fixture.
  expect(payload.org_id, `${tenant.key} session is bound to its own org`).toBe(tenant.orgId)

  await page.waitForURL(`${BASE_URL}/`)
  await waitForHydration(page)
}

/**
 * Cap in-flight module requests per browser context.
 *
 * The Console runs under `nuxt dev`, which serves the module graph unbundled: a
 * single full-page load issues hundreds of `/_nuxt/**` requests, and the journey
 * repeats that across two contexts and many deep links. Chromium rejects the
 * burst with `net::ERR_INSUFFICIENT_RESOURCES`, which aborts hydration and makes
 * the journey fail for a reason unrelated to any tenant assertion.
 *
 * Proxying those module requests through the test process with a concurrency cap
 * keeps Chromium's network stack out of the burst; the bytes served, the URLs
 * and every assertion are unchanged. This is harness backpressure only.
 */
async function capModuleRequests(context: BrowserContext, max = 24): Promise<void> {
  let active = 0
  const waiting: Array<() => void> = []
  await context.route("**/_nuxt/**", async (route) => {
    if (active >= max) await new Promise<void>((resolve) => waiting.push(resolve))
    active += 1
    try {
      const response = await route.fetch()
      await route.fulfill({ response })
    } catch {
      await route.abort()
    } finally {
      active -= 1
      waiting.shift()?.()
    }
  })
}

async function openSession(browser: Browser, tenant: TenantState): Promise<Session> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true })
  await capModuleRequests(context)
  const page = await context.newPage()
  page.setDefaultTimeout(20_000)
  page.setDefaultNavigationTimeout(30_000)
  await signIn(page, tenant, readPat(tenant))
  return { context, page }
}

async function accessCookie(context: BrowserContext): Promise<string | undefined> {
  const cookies = await context.cookies(BASE_URL)
  return cookies.find((cookie) => cookie.name === "ibex_session")?.value
}

function ownRecordId(tenant: TenantState, surface: Surface): string {
  if (surface === "agents") return tenant.agentId
  return surface === "memories" ? tenant.memoryId : tenant.sessionId
}

function verdictFor(surface: Surface): string {
  return surface === "agents" ? "Agent not found" : surface === "memories" ? "Memory not found" : "Session not found"
}

function ownHeading(tenant: TenantState, surface: Surface, id: string): string {
  if (surface === "agents") return tenant.agentName
  return `${surface === "memories" ? "Memory" : "Session"} ${id.slice(0, 8)}`
}

/** Every identifier a foreign record carries; none may appear in a refusal payload. */
function foreignIdentifiers(tenant: TenantState): string[] {
  return [
    tenant.orgId,
    tenant.name,
    tenant.slug,
    tenant.agentId,
    tenant.agentName,
    tenant.agentSlug,
    tenant.memoryId,
    tenant.sessionId,
    tenant.sessionExternalId,
  ]
}

async function expectOwnContext(context: BrowserContext, tenant: TenantState): Promise<void> {
  const response = await context.request.get("/api/operator/context")
  expect(response.status(), `${tenant.key} context`).toBe(200)
  // The BFF contract deliberately omits org_id: tenant authority does not
  // reach the browser. The org binding is proven by the login response above.
  const body = (await response.json()) as {
    org_name?: string
    org_slug?: string
    role?: string
  }
  expect(body.org_name).toBe(tenant.name)
  expect(body.org_slug).toBe(tenant.slug)
  expect(body.role).toBe("owner")
}

/** Owner side: the BFF serves the org's own detail record and the page renders it. */
async function expectOwnDetail(session: Session, tenant: TenantState, surface: Surface): Promise<void> {
  const id = ownRecordId(tenant, surface)
  const response = await session.context.request.get(`/api/operator/${surface}/${id}`)
  expect(response.status(), `${tenant.key} reads its own ${surface} detail`).toBe(200)
  const body = (await response.json()) as {
    id?: string
    name?: string
    slug?: string
    agent_id?: string
    external_id?: string | null
  }
  expect(body.id, `${tenant.key} ${surface} detail id`).toBe(id)
  if (surface === "agents") {
    expect(body.name).toBe(tenant.agentName)
    expect(body.slug).toBe(tenant.agentSlug)
  } else {
    expect(body.agent_id, `${tenant.key} ${surface} belongs to its own agent`).toBe(tenant.agentId)
  }
  if (surface === "sessions") {
    expect(body.external_id).toBe(tenant.sessionExternalId)
  }

  await session.page.goto(`/${surface}/${id}`)
  await waitForHydration(session.page)
  await expect(
    session.page.getByRole("heading", { name: ownHeading(tenant, surface, id), level: 1 }),
    `${tenant.key} renders its own ${surface} record`,
  ).toBeVisible()
  await expect(
    session.page.getByRole("heading", { name: verdictFor(surface) }),
    `${tenant.key} own ${surface} is not a not-found verdict`,
  ).toHaveCount(0)
}

/**
 * Cross-tenant side: the BFF answers 404, the error payload carries no foreign
 * identifier at all, and the page renders a not-found verdict without the
 * foreign organisation's or agent's names.
 *
 * The requested record id is necessarily in the address bar and in the BFF's
 * development error `url` echo; that is the id the caller already supplied, not
 * a leak. The assertions exclude only that requested id and check every other
 * foreign identifier.
 */
async function expectForeignRefused(
  session: Session,
  requester: TenantState,
  foreign: TenantState,
  surface: Surface,
): Promise<void> {
  const foreignId = ownRecordId(foreign, surface)

  const response = await session.context.request.get(`/api/operator/${surface}/${foreignId}`)
  expect(response.status(), `${requester.key} asking for ${foreign.key} ${surface}`).toBe(404)
  const text = await response.text()
  const payload = text.length > 0 ? (JSON.parse(text) as { data?: unknown }) : {}
  const errorPayload = JSON.stringify(payload.data ?? payload)
  for (const identifier of foreignIdentifiers(foreign)) {
    expect(errorPayload, `${requester.key} ${surface} error payload leaks ${foreign.key} data`).not.toContain(
      identifier,
    )
  }
  for (const identifier of foreignIdentifiers(foreign).filter((value) => value !== foreignId)) {
    expect(text, `${requester.key} ${surface} refusal leaks ${foreign.key} data`).not.toContain(identifier)
  }

  await session.page.goto(`/${surface}/${foreignId}`)
  await waitForHydration(session.page)
  await expect(
    session.page.getByRole("heading", { name: verdictFor(surface) }),
    `${requester.key} sees ${surface} not found for ${foreign.key}`,
  ).toBeVisible()
  await expect(
    session.page.getByRole("heading", { name: "An operator session is required" }),
    `${requester.key} is signed in, so this is a not-found and not a 401`,
  ).toHaveCount(0)
  await expect(
    session.page.getByRole("heading", { name: ownHeading(foreign, surface, foreignId), level: 1 }),
    `${requester.key} does not render ${foreign.key}'s ${surface}`,
  ).toHaveCount(0)

  const pageText = (await session.page.textContent("body")) ?? ""
  // Check every foreign identifier except the record id the caller supplied:
  // that id is in the address bar and the development error `url` echo by
  // definition. On the agents surface it is `agentId`; on memories and sessions
  // `agentId` is a different id and is still asserted.
  for (const identifier of [
    foreign.orgId,
    foreign.name,
    foreign.slug,
    foreign.agentId,
    foreign.agentName,
    foreign.agentSlug,
  ].filter((value) => value !== foreignId)) {
    expect(pageText, `${requester.key} ${surface} page leaks ${foreign.key}`).not.toContain(identifier)
  }
  expect(pageText, `${requester.key} ${surface} page leaks a foreign external id`).not.toContain(
    foreign.sessionExternalId,
  )
}

test("two real organisations read their own records and are refused the other's without a leak", async ({
  browser,
}) => {
  test.setTimeout(240_000)
  const state = readStackState()
  expect(state.baseURL).toBe(BASE_URL)
  expect(state.tenants, "the launcher provisioned two organisations").toHaveLength(2)

  const [alpha, beta] = state.tenants as [TenantState, TenantState]
  const alphaSession = await openSession(browser, alpha)
  const betaSession = await openSession(browser, beta)

  // Two sessions, not one session used twice. Presence and distinctness are
  // compared as booleans so a failure never prints a session token.
  const alphaAccess = await accessCookie(alphaSession.context)
  const betaAccess = await accessCookie(betaSession.context)
  expect(Boolean(alphaAccess), "alpha holds an access cookie").toBe(true)
  expect(Boolean(betaAccess), "beta holds an access cookie").toBe(true)
  const distinctSessions = new Set([alphaAccess, betaAccess]).size === 2
  expect(distinctSessions, "alpha and beta hold two distinct sessions").toBe(true)

  expect(alpha.orgId).not.toBe(beta.orgId)
  await expectOwnContext(alphaSession.context, alpha)
  await expectOwnContext(betaSession.context, beta)

  // Owner-positive controls for every surface, on both organisations.
  for (const [session, tenant] of [
    [alphaSession, alpha],
    [betaSession, beta],
  ] as const) {
    for (const surface of ["agents", "memories", "sessions"] as const) {
      await expectOwnDetail(session, tenant, surface)
    }
  }

  // Cross-tenant negatives, symmetric.
  for (const [session, requester, foreign] of [
    [alphaSession, alpha, beta],
    [betaSession, beta, alpha],
  ] as const) {
    for (const surface of ["agents", "memories", "sessions"] as const) {
      await expectForeignRefused(session, requester, foreign, surface)
    }
  }

  // A refusal is not a sign-out: the cookies survive and the owner still reads.
  // Compared as booleans so a failure never prints a session token.
  const alphaCookieSurvives = (await accessCookie(alphaSession.context)) === alphaAccess
  expect(alphaCookieSurvives, "alpha session cookie survives a foreign read").toBe(true)
  const betaCookieSurvives = (await accessCookie(betaSession.context)) === betaAccess
  expect(betaCookieSurvives, "beta session cookie survives a foreign read").toBe(true)
  await alphaSession.page.goto(`/agents/${alpha.agentId}`)
  await waitForHydration(alphaSession.page)
  await expect(
    alphaSession.page.getByRole("heading", { name: alpha.agentName, level: 1 }),
  ).toBeVisible()
})
