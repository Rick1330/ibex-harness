import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test"
import {
  ACCESS_COOKIE,
  BASE_URL,
  capModuleRequests,
  cookieValue,
  readPat,
  readStackState,
  signIn,
  waitForHydration,
  type TenantState,
} from "./real-stack-journey"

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

type Surface = "agents" | "memories" | "sessions"
type Session = { context: BrowserContext; page: Page }

async function openSession(browser: Browser, tenant: TenantState): Promise<Session> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true })
  await capModuleRequests(context)
  const page = await context.newPage()
  page.setDefaultTimeout(20_000)
  page.setDefaultNavigationTimeout(30_000)
  await signIn(page, tenant, readPat(tenant))
  return { context, page }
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
  const alphaAccess = await cookieValue(alphaSession.context, ACCESS_COOKIE)
  const betaAccess = await cookieValue(betaSession.context, ACCESS_COOKIE)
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
  const alphaCookieSurvives = (await cookieValue(alphaSession.context, ACCESS_COOKIE)) === alphaAccess
  expect(alphaCookieSurvives, "alpha session cookie survives a foreign read").toBe(true)
  const betaCookieSurvives = (await cookieValue(betaSession.context, ACCESS_COOKIE)) === betaAccess
  expect(betaCookieSurvives, "beta session cookie survives a foreign read").toBe(true)
  await alphaSession.page.goto(`/agents/${alpha.agentId}`)
  await waitForHydration(alphaSession.page)
  await expect(
    alphaSession.page.getByRole("heading", { name: alpha.agentName, level: 1 }),
  ).toBeVisible()
})
