import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test"
import {
  ACCESS_COOKIE,
  ORG_A,
  ORG_B,
  type TenantOrg,
  consoleOrigin,
  cookieValue,
  resetStandIn,
  signIn,
  standInRequests,
  waitForHydration,
} from "./journeys"

/**
 * BFF contract coverage for two signed-in console sessions against a synthetic upstream.
 *
 * Two browser contexts hold two sessions, each issued by `POST
 * /api/operator/session/login` for a different org. Each session reads its own
 * agent, memory and session detail, and then each is pointed at the other org's
 * record id — an id the stand-in holds and serves to its real owner. The
 * assertion is that the BFF forwards the session it was given, answers 404, and
 * the page renders a not-found verdict without the other org's data, rather than
 * serving the record because the URL asked for it.
 *
 * What this proves, and what it does not: the upstream is the loopback stand-in
 * in `e2e/live-stack.mjs`, not the real API. This is Console/BFF contract
 * coverage — the access cookie is forwarded, an upstream 404 becomes a
 * not-found verdict, and a refusal does not sign the session out. It is not
 * tenant isolation and not end-to-end tenancy.
 *
 * P2-07 stays open. Proving isolation needs two provisioned orgs against the
 * real API; the upstream's own isolation is covered by
 * `services/api/tests/integration/test_operator_route_tenancy.py` and the
 * per-resource RLS suites, which this journey does not substitute for. There is
 * no tenant-provisioning route (P1-40), and this host has no database or object
 * storage outside a container runtime, so the journey runs against the stand-in
 * seam that `test:e2e:live` already uses rather than being skipped wholesale.
 */

type DetailSurface = "memories" | "sessions"

function detailId(org: TenantOrg, surface: DetailSurface): string {
  return surface === "memories" ? org.memoryId : org.sessionId
}

/** Owner-side control: the org's own detail route serves that record. */
async function expectOwnDetailServed(
  context: BrowserContext,
  org: TenantOrg,
  surface: DetailSurface,
): Promise<void> {
  const id = detailId(org, surface)
  const response = await context.request.get(`/api/operator/${surface}/${id}`)
  expect(response.status(), `${org.slug} reading its own ${surface} detail`).toBe(200)
  const body = (await response.json()) as {
    id?: string
    agent_id?: string
    external_id?: string | null
  }
  expect(body.id, `${org.slug} ${surface} detail carries its own record id`).toBe(id)
  expect(body.agent_id, `${org.slug} ${surface} detail carries its own agent`).toBe(org.agentId)
  if (surface === "sessions") {
    expect(body.external_id, `${org.slug} session detail carries its own external id`).toBe(
      org.sessionExternalId,
    )
  }
}

/**
 * Owner-side page control: the org's own detail page renders the record heading,
 * not the not-found verdict. Without this, a regression that made every detail
 * page report "not found" would leave the foreign-page negatives below passing.
 */
async function expectOwnDetailPage(
  page: Page,
  org: TenantOrg,
  surface: DetailSurface,
): Promise<void> {
  const id = detailId(org, surface)
  const heading = surface === "memories" ? `Memory ${id.slice(0, 8)}` : `Session ${id.slice(0, 8)}`
  const verdict = surface === "memories" ? "Memory not found" : "Session not found"

  await page.goto(`/${surface}/${id}`)
  await waitForHydration(page)

  await expect(
    page.getByRole("heading", { name: heading, level: 1 }),
    `${org.slug} renders its own ${surface} record`,
  ).toBeVisible()
  await expect(page.getByRole("heading", { name: verdict })).toHaveCount(0)
}

/** The context's own org, read through the context-bound session. */
async function expectOwnContext(context: BrowserContext, org: TenantOrg): Promise<void> {
  const response = await context.request.get("/api/operator/context")
  expect(response.status(), `${org.slug} reading its own operator context`).toBe(200)
  const body = (await response.json()) as { org_name?: string; org_slug?: string }
  expect(body.org_slug, `${org.slug} context resolves to its own org`).toBe(org.slug)
  expect(body.org_name, `${org.slug} context names its own org`).toBe(org.name)
}

/**
 * Cross-tenant negative: the requester's session, pointed at the other org's
 * record, gets a 404 at the BFF and a not-found verdict in the browser, with
 * none of the other org's identifiers in either body.
 */
async function expectForeignDetailRefused(options: {
  page: Page
  context: BrowserContext
  requester: TenantOrg
  foreign: TenantOrg
  surface: DetailSurface
}): Promise<void> {
  const { page, context, requester, foreign, surface } = options
  const id = detailId(foreign, surface)
  const verdict = surface === "memories" ? "Memory not found" : "Session not found"

  const response = await context.request.get(`/api/operator/${surface}/${id}`)
  expect(
    response.status(),
    `${requester.slug} asking for ${foreign.slug}'s ${surface} detail`,
  ).toBe(404)
  const body = await response.text()
  // Surface-specific: a memory detail carries `agent_id`; a session detail carries
  // `agent_id` and `external_id`. Asserting a session-only field against a memory
  // response would pass without testing anything.
  expect(body).not.toContain(foreign.agentId)
  if (surface === "sessions") {
    expect(body).not.toContain(foreign.sessionExternalId)
  }

  await page.goto(`/${surface}/${id}`)
  await waitForHydration(page)

  // A not-found verdict, not a rendered record and not an auth refusal.
  await expect(page.getByRole("heading", { name: verdict })).toBeVisible()
  await expect(page.getByRole("heading", { name: /An operator session is required/ })).toHaveCount(0)
  await expect(page.getByText(foreign.agentId, { exact: false })).toHaveCount(0)
  if (surface === "sessions") {
    await expect(page.getByText(foreign.sessionExternalId, { exact: false })).toHaveCount(0)
  }
}

async function openSession(browser: Browser, pat: string) {
  const context = await browser.newContext({
    baseURL: consoleOrigin,
    ignoreHTTPSErrors: true,
  })
  const page = await context.newPage()
  await signIn(page, pat)
  return { context, page }
}

async function expectOwnAccount(page: Page, org: TenantOrg): Promise<void> {
  await expect(page.getByText(new RegExp(`${org.name} · ${org.slug}`))).toBeVisible()
  await page.goto(`/agents/${org.agentId}`)
  await expect(page.getByRole("heading", { name: org.agentName })).toBeVisible()
}

async function expectRefused(
  page: Page,
  context: BrowserContext,
  org: TenantOrg,
): Promise<void> {
  await page.goto(`/agents/${org.agentId}`)

  // A not-found verdict, not a rendered record and not a silent fallback.
  await expect(page.getByRole("heading", { name: "Agent not found" })).toBeVisible()
  await expect(
    page.getByText(/does not exist in the current organization/),
  ).toBeVisible()
  // Not an authorization verdict either: the record is reported absent, which
  // is the same answer a nonexistent id gets and so leaks no existence.
  await expect(
    page.getByRole("heading", { name: "An operator session is required to read this agent" }),
  ).toHaveCount(0)
  await expect(page.getByRole("heading", { name: org.agentName })).toHaveCount(0)
  await expect(page.getByText(org.agentName, { exact: false })).toHaveCount(0)
  // The record id is in the address bar and therefore in the breadcrumb; the
  // slug only exists in the record, so its absence is the data assertion.
  await expect(page.getByText(org.agentSlug, { exact: false })).toHaveCount(0)

  // The refusal came from the operator API through this session, and the session
  // itself survived: a not-found is not a sign-out.
  expect(await cookieValue(context, ACCESS_COOKIE)).toBeTruthy()

  const response = await context.request.get(`/api/operator/agents/${org.agentId}`)
  expect(response.status()).toBe(404)
  expect(await response.text()).not.toContain(org.agentName)
}

test("org A's session cannot read org B's record, and the console says so", async ({
  browser,
  request,
}) => {
  test.setTimeout(120_000)
  await resetStandIn(request)

  const a = await openSession(browser, ORG_A.pat)
  const b = await openSession(browser, ORG_B.pat)

  // Two sessions, not one session used twice.
  const accessA = await cookieValue(a.context, ACCESS_COOKIE)
  const accessB = await cookieValue(b.context, ACCESS_COOKIE)
  expect(accessA).toBeTruthy()
  expect(accessB).toBeTruthy()
  expect(accessA).not.toBe(accessB)

  // Control: each session reads its own tenant, so a refusal below is not a
  // page that cannot render anything.
  await expectOwnAccount(a.page, ORG_A)
  await expectOwnAccount(b.page, ORG_B)

  // Owner-side API controls for the detail surfaces below. Each org's own
  // memory and session are served, so a 404 for the other org's id is a
  // refusal rather than a surface that cannot render.
  await expectOwnDetailServed(a.context, ORG_A, "memories")
  await expectOwnDetailServed(a.context, ORG_A, "sessions")
  await expectOwnDetailServed(b.context, ORG_B, "memories")
  await expectOwnDetailServed(b.context, ORG_B, "sessions")

  // Owner-side page controls: each org's own detail page renders the record, so a
  // "not found" on the foreign pages below is a refusal and not a broken surface.
  await expectOwnDetailPage(a.page, ORG_A, "memories")
  await expectOwnDetailPage(a.page, ORG_A, "sessions")
  await expectOwnDetailPage(b.page, ORG_B, "memories")
  await expectOwnDetailPage(b.page, ORG_B, "sessions")

  // Both cookie jars still resolve to their own org.
  await expectOwnContext(a.context, ORG_A)
  await expectOwnContext(b.context, ORG_B)

  // Org A pointed at org B's record.
  await expectRefused(a.page, a.context, ORG_B)
  // And the boundary is symmetric.
  await expectRefused(b.page, b.context, ORG_A)

  // The same two sessions, pointed at the other org's memory and session.
  await expectForeignDetailRefused({
    page: a.page,
    context: a.context,
    requester: ORG_A,
    foreign: ORG_B,
    surface: "memories",
  })
  await expectForeignDetailRefused({
    page: a.page,
    context: a.context,
    requester: ORG_A,
    foreign: ORG_B,
    surface: "sessions",
  })
  await expectForeignDetailRefused({
    page: b.page,
    context: b.context,
    requester: ORG_B,
    foreign: ORG_A,
    surface: "memories",
  })
  await expectForeignDetailRefused({
    page: b.page,
    context: b.context,
    requester: ORG_B,
    foreign: ORG_A,
    surface: "sessions",
  })

  // A refusal is not a sign-out: each context keeps the access cookie it had
  // before it asked for a foreign record.
  expect(await cookieValue(a.context, ACCESS_COOKIE)).toBe(accessA)
  expect(await cookieValue(b.context, ACCESS_COOKIE)).toBe(accessB)

  // Org A's session is intact after the refusal.
  await a.page.goto(`/agents/${ORG_A.agentId}`)
  await expect(a.page.getByRole("heading", { name: ORG_A.agentName })).toBeVisible()

  // Upstream evidence: each org's cookie reached the API, and the API answered
  // 404 for the other org's record id rather than serving it.
  const entries = await standInRequests(request)
  const upstreamRead = (orgKey: string, surface: "agents" | DetailSurface, id: string, status: number) =>
    entries.filter(
      (entry) =>
        entry.path === `/v1/operator/${surface}/${id}` &&
        entry.org === orgKey &&
        entry.status === status,
    )

  expect(upstreamRead("a", "agents", ORG_B.agentId, 404).length).toBeGreaterThan(0)
  expect(upstreamRead("b", "agents", ORG_A.agentId, 404).length).toBeGreaterThan(0)
  expect(
    upstreamRead("b", "agents", ORG_B.agentId, 200).length,
    "org B could still read its own record",
  ).toBeGreaterThan(0)

  // Owner reads were recorded against the owner with a 200.
  for (const [orgKey, org] of [["a", ORG_A], ["b", ORG_B]] as const) {
    for (const surface of ["memories", "sessions"] as const) {
      expect(
        upstreamRead(orgKey, surface, detailId(org, surface), 200).length,
        `${org.slug} read its own ${surface} detail`,
      ).toBeGreaterThan(0)
    }
  }

  // Foreign reads were recorded against the requester with a 404. A 200 for the
  // same id would mean the stand-in served it across the tenant.
  for (const [orgKey, requester, foreign] of [
    ["a", ORG_A, ORG_B],
    ["b", ORG_B, ORG_A],
  ] as const) {
    for (const surface of ["memories", "sessions"] as const) {
      const id = detailId(foreign, surface)
      expect(
        upstreamRead(orgKey, surface, id, 404).length,
        `${requester.slug} was refused ${foreign.slug}'s ${surface} detail`,
      ).toBeGreaterThan(0)
      // Regression guard for the stand-in, not a live-discriminating assertion.
      expect(
        upstreamRead(orgKey, surface, id, 200).length,
        `${requester.slug} was never served ${foreign.slug}'s ${surface} detail`,
      ).toBe(0)
    }
  }
})
