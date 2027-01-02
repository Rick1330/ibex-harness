import { expect, test, type Browser, type BrowserContext } from "@playwright/test"
import {
  ACCESS_COOKIE,
  CSRF_COOKIE,
  REFRESH_COOKIE,
  capModuleRequests,
  cookieValue,
  readPat,
  readStackState,
  requireCookie,
  requiredString,
  signIn,
  waitForHydration,
  type TenantState,
} from "./real-stack-journey"

/**
 * P0-04 — the clean-browser session journey against the real stack.
 *
 * `real-tenant-journey.spec.ts` starts from an empty browser too, but it reads
 * tenant data through the BFF's request context. This spec drives the whole
 * surface a person drives — `/login`, the cookie jar, a live page, a reload with
 * only the refresh cookie left, `/logout` — and checks the browser-side
 * promises directly. No cookie is supplied to the context: no `storageState`,
 * no seeded jar, no fixture token. `live-d1.spec.ts` mints its own session; this
 * file cannot, because it never touches the API's session routes directly.
 *
 * The stack is the one `e2e/real-stack.mjs` starts: PostgreSQL, AuthService, the
 * Python API over TLS, the Nuxt Console and its Nitro BFF over TLS. The PAT is
 * read from the 0600 file the launcher's bootstrap wrote; it is never logged,
 * asserted against, or written into an artefact.
 *
 * Development limitation, recorded here so it is executable rather than prose:
 * `services/api/app/routers/session.py:482-495` skips `_logout_via_auth` when
 * `IBEX_ENV=development`. Logout therefore clears this browser's cookies but
 * does not revoke the access token; it stays valid until it expires. This
 * journey proves cookie removal, not revocation. P0-22 owns the non-development
 * revocation proof; this pack must not be cited as that proof. The second test
 * characterises the gap so it cannot be mistaken for a guarantee, and production
 * must not inherit it.
 */

async function openCleanContext(browser: Browser, baseURL: string): Promise<BrowserContext> {
  // No `storageState`, no cookies: the point of the journey is that none are
  // supplied. `ignoreHTTPSErrors` only trusts the fixture's one-day certificate.
  const context = await browser.newContext({ baseURL, ignoreHTTPSErrors: true })
  // This spec performs seven full page loads against `nuxt dev`, the same burst
  // that aborts hydration with `ERR_INSUFFICIENT_RESOURCES` when unbounded.
  await capModuleRequests(context)
  return context
}

test("a clean browser signs in, reads a live page, rotates an access cookie, and signs out", async ({
  browser,
}) => {
  test.setTimeout(240_000)
  const state = readStackState()
  expect(state.tenants, "the launcher provisioned two organisations").toHaveLength(2)
  const tenant = state.tenants[0] as TenantState
  const pat = readPat(tenant)

  const context = await openCleanContext(browser, state.baseURL)
  const page = await context.newPage()
  page.setDefaultTimeout(30_000)
  page.setDefaultNavigationTimeout(90_000)

  try {
    // 1. A browser that has never visited the Console holds nothing, and a live
    // surface with no session says so instead of inventing a tenant. The count
    // is asserted rather than the cookie array: a failed array comparison would
    // print whatever session cookies the browser happened to hold.
    expect((await context.cookies()).length, "a fresh browser holds no cookies").toBe(0)

    // `?demo=0` pins the fail-closed live path. The stack runs `nuxt dev`, where
    // preview fixtures are on by default (`app/lib/console-demo.ts`,
    // `CONSOLE_DEMO_ENABLED = import.meta.dev`); a production build never
    // enables them. Without the switch the root would render preview data, not
    // the signed-out state, so this is the same pin `login-journey.spec.ts` uses.
    await page.goto("/?demo=0")
    await waitForHydration(page)
    await expect(
      page.getByRole("heading", { name: "Sign in to read this organization." }),
    ).toBeVisible()
    await expect(page.getByText(tenant.name, { exact: true })).toHaveCount(0)
    await expect(page.getByText(tenant.agentName, { exact: true })).toHaveCount(0)

    // 2. Sign in through the real form. `signIn` performs the BFF's login relay
    // assertions: the route answered 200 and the session is bound to this
    // tenant's org in AuthService, not to a fixture. It also returns the login
    // response's `Set-Cookie` headers.
    const loginCookies = await signIn(page, tenant, pat)
    expect(loginCookies.length, "the login response sets session cookies").toBeGreaterThan(0)

    // The response is the authority for what login set. The page read in step 3
    // can restore a missing `ibex_session` through the server-side refresh, so a
    // login regression that dropped the access cookie would still leave a full
    // jar. These checks run before that read. Each cookie is located by name and
    // asserted as a boolean, so a failure message cannot print a token value.
    const accessSetCookie = loginCookies.find((cookie) => cookie.startsWith(`${ACCESS_COOKIE}=`))
    expect(Boolean(accessSetCookie), "the login response sets the access cookie").toBe(true)
    expect(
      accessSetCookie?.toLowerCase().includes("httponly") === true,
      "the login response marks the access cookie HttpOnly",
    ).toBe(true)

    const refreshSetCookie = loginCookies.find((cookie) => cookie.startsWith(`${REFRESH_COOKIE}=`))
    expect(Boolean(refreshSetCookie), "the login response sets the refresh cookie").toBe(true)
    expect(
      refreshSetCookie?.toLowerCase().includes("httponly") === true,
      "the login response marks the refresh cookie HttpOnly",
    ).toBe(true)

    // 3. A live page backed by the real API. The BFF's context read is 200 and
    // names this tenant; the page renders this tenant's own agent record rather
    // than the sign-in verdict.
    await page.goto(`/agents/${tenant.agentId}`)
    await waitForHydration(page)
    const contextResponse = await context.request.get("/api/operator/context")
    expect(contextResponse.status(), "the live context read is authorised").toBe(200)
    const contextBody = (await contextResponse.json()) as { org_name?: string; org_slug?: string }
    expect(contextBody.org_name, "the context read names this tenant").toBe(tenant.name)
    expect(contextBody.org_slug, "the context read carries this tenant's slug").toBe(tenant.slug)
    await expect(
      page.getByRole("heading", { name: tenant.agentName, level: 1 }),
      "the live page renders this tenant's agent",
    ).toBeVisible()
    await expect(
      page.getByRole("heading", { name: "Sign in to read this organization." }),
      "the live page is not the sign-in state",
    ).toHaveCount(0)

    // 4. The cookie jar the login relay produced. Flags are the API's decision
    // and the BFF relays them verbatim, so these are the real values. The stack
    // sets `DASHBOARD_COOKIE_SECURE=true` (`e2e/playwright.real.config.ts`)
    // because the API's development default omits `Secure`; the browser contract
    // under test is the production flag, not a rewritten header. That flag is
    // load-bearing: `services/api/app/config.py:440-442` refuses to start with a
    // non-Secure cookie outside development, so this is the deployment contract
    // held under test on a development stack.
    const access = await requireCookie(context, ACCESS_COOKIE)
    expect(access.httpOnly, "the access cookie is HttpOnly").toBe(true)
    expect(access.secure, "the access cookie is Secure").toBe(true)
    expect(access.sameSite, "the access cookie is SameSite=Lax").toBe("Lax")
    expect(access.path, "the access cookie is scoped to /").toBe("/")
    const accessToken = requiredString(access.value, "the access cookie carries a value")

    const refresh = await requireCookie(context, REFRESH_COOKIE)
    expect(refresh.httpOnly, "the refresh cookie is HttpOnly").toBe(true)
    expect(refresh.secure, "the refresh cookie is Secure").toBe(true)
    expect(refresh.sameSite, "the refresh cookie is SameSite=Lax").toBe("Lax")
    expect(refresh.path, "the refresh cookie is scoped to /").toBe("/")
    const refreshToken = requiredString(refresh.value, "the refresh cookie carries a value")

    const csrf = await requireCookie(context, CSRF_COOKIE)
    expect(csrf.httpOnly, "the CSRF cookie is deliberately readable").toBe(false)
    const csrfToken = requiredString(csrf.value, "the CSRF cookie carries a value")

    const readable = await page.evaluate(() => document.cookie)
    expect(readable.includes(`${ACCESS_COOKIE}=`), "the access cookie is not script-readable").toBe(false)
    expect(readable.includes(`${REFRESH_COOKIE}=`), "the refresh cookie is not script-readable").toBe(false)
    expect(readable.includes(`${CSRF_COOKIE}=`), "the CSRF cookie is script-readable").toBe(true)

    // The PAT travelled once, in the login body. It must not be in the address
    // bar, in either web storage, or in the rendered document.
    expect(page.url().includes(pat), "the PAT is not in the URL").toBe(false)
    const storage = await page.evaluate(() => {
      const dump = (store: Storage) =>
        Array.from({ length: store.length }, (_, index) => {
          const key = store.key(index)
          return key ? `${key}=${store.getItem(key)}` : ""
        }).join("\n")
      return `${dump(localStorage)}\n${dump(sessionStorage)}`
    })
    expect(storage.includes(pat), "the PAT is not in localStorage or sessionStorage").toBe(false)
    expect((await page.content()).includes(pat), "the PAT is not in the rendered HTML").toBe(false)

    // 5. Refresh. The Console never calls the refresh route from the browser: an
    // access cookie expired or missing on the next read is rotated server-side
    // by the BFF using the refresh cookie. Dropping only the access cookie is
    // exactly that state. A reload must stay authenticated and receive a new
    // access token, while the refresh and CSRF cookies survive the rotation.
    await context.clearCookies({ name: ACCESS_COOKIE })
    // Every cookie check below is a boolean: a failed value assertion would
    // print the token it received.
    expect(
      (await cookieValue(context, ACCESS_COOKIE)) === undefined,
      "only the access cookie was removed",
    ).toBe(true)
    expect(
      (await cookieValue(context, REFRESH_COOKIE)) !== undefined,
      "the refresh cookie is still present",
    ).toBe(true)
    expect(
      (await cookieValue(context, CSRF_COOKIE)) !== undefined,
      "the CSRF cookie is still present",
    ).toBe(true)

    await page.reload()
    await waitForHydration(page)
    await expect(
      page.getByRole("heading", { name: tenant.agentName, level: 1 }),
      "the reload stayed authenticated",
    ).toBeVisible()

    const rotatedToken = requiredString(
      await cookieValue(context, ACCESS_COOKIE),
      "the BFF rotation reissued an access cookie",
    )
    // Compared as booleans so a failure report never prints either token.
    expect(
      rotatedToken === accessToken,
      "the rotation issued a different access token",
    ).toBe(false)

    const rotatedRefresh = requiredString(
      await cookieValue(context, REFRESH_COOKIE),
      "the refresh cookie still carries a value after rotation",
    )
    expect(
      rotatedRefresh === refreshToken,
      "the rotation left the refresh cookie unchanged",
    ).toBe(true)

    const rotatedCsrf = requiredString(
      await cookieValue(context, CSRF_COOKIE),
      "the CSRF cookie still carries a value after rotation",
    )
    // The API re-mints the CSRF token on refresh
    // (`services/api/app/routers/session.py:426-441`, pinned by
    // `services/api/tests/unit/operator/test_operator_session.py:135-149`), so
    // the cookie survives with a rotated value rather than the login value.
    expect(
      rotatedCsrf === csrfToken,
      "the rotation re-minted the CSRF cookie",
    ).toBe(false)

    // 6. Positive control for the denial below: while this session is live, the
    // same agents list serves this tenant's agent. Without it, a list that
    // refused every session would satisfy the post-logout denial just as well.
    await page.goto("/agents")
    await waitForHydration(page)
    await expect(
      page
        .getByRole("grid", { name: "Agent inventory" })
        .getByRole("row")
        .filter({ hasText: tenant.agentName }),
      "the signed-in agents list serves this tenant's agent",
    ).toHaveCount(1)

    // 7. Sign out through the Console's own route. The BFF appends the deletion
    // cookies before calling the API, so the browser is signed out even if the
    // upstream call fails.
    await page.goto("/logout")
    await page.waitForURL((url) => url.pathname === "/login")
    await expect(page.getByRole("heading", { name: "Sign in to IBEX Console" })).toBeVisible()
    expect(
      (await cookieValue(context, ACCESS_COOKIE)) === undefined,
      "logout removed the access cookie",
    ).toBe(true)
    expect(
      (await cookieValue(context, REFRESH_COOKIE)) === undefined,
      "logout removed the refresh cookie",
    ).toBe(true)

    // 8. A protected navigation after logout renders the signed-out state, not
    // this tenant's data. The agents list has no preview fixtures, so there is
    // nothing to fall back to. This is cookie removal, not revocation: in
    // development the token itself stays valid (P0-22 owns that proof).
    await page.goto("/agents")
    await waitForHydration(page)
    await expect(
      page.getByRole("heading", { name: "An operator session is required to read agents" }),
    ).toBeVisible()
    await expect(page.getByRole("grid", { name: "Agent inventory" })).toHaveCount(0)
    await expect(page.getByText(tenant.agentName, { exact: true })).toHaveCount(0)
    await expect(page.getByText(tenant.name, { exact: true })).toHaveCount(0)
  } finally {
    // A failed assertion may already have closed the context; a second close
    // must not mask the real failure.
    await context.close().catch(() => undefined)
  }
})

/**
 * Characterises the development limitation, not a guarantee.
 *
 * `services/api/app/routers/session.py:482-495` only calls `_logout_via_auth`
 * when `IBEX_ENV != "development"`. In development logout clears the browser's
 * cookies and leaves the token valid until its own expiry. This test proves that
 * is what the real stack does today, so the gap cannot be mistaken for a
 * revocation proof. Production revokes through AuthService; this stack does not.
 *
 * Delete when session revocation is exercised by a non-development profile
 * (P0-22).
 */
test("development logout clears cookies but does not revoke the access token (known limitation)", async ({
  browser,
}) => {
  test.setTimeout(240_000)
  const state = readStackState()
  expect(state.tenants, "the launcher provisioned two organisations").toHaveLength(2)
  const tenant = state.tenants[0] as TenantState
  const pat = readPat(tenant)

  const context = await openCleanContext(browser, state.baseURL)
  const page = await context.newPage()
  page.setDefaultTimeout(30_000)
  page.setDefaultNavigationTimeout(90_000)

  try {
    await signIn(page, tenant, pat)
    const accessToken = requiredString(
      await cookieValue(context, ACCESS_COOKIE),
      "the login issued an access cookie",
    )

    await page.goto("/logout")
    await page.waitForURL((url) => url.pathname === "/login")
    // Compared as a boolean so a failure report never prints the token.
    expect(
      (await cookieValue(context, ACCESS_COOKIE)) === undefined,
      "logout cleared the browser cookie",
    ).toBe(true)

    // Replay the token the browser no longer holds. Development validation is a
    // local HMAC verify with no revocation lookup, so it still authenticates.
    //
    // The explicit `cookie` header carries the access token, and Playwright's
    // request-call log lists request headers. A connection error would embed that
    // log in the thrown error, so catch it and rethrow a message-only error with
    // no cause. The token cannot reach an assertion report this way.
    const replay = await context.request
      .get("/api/operator/context", {
        headers: { cookie: `${ACCESS_COOKIE}=${accessToken}` },
      })
      .catch(() => {
        throw new Error("session replay request failed")
      })
    expect(replay.status(), "the pre-logout access token still authenticates in development").toBe(200)
    const replayBody = (await replay.json()) as { org_name?: string }
    expect(replayBody.org_name, "the replayed token still resolves this tenant").toBe(tenant.name)
  } finally {
    // A failed assertion may already have closed the context; a second close
    // must not mask the real failure.
    await context.close().catch(() => undefined)
  }
})
