import { expect, test } from "@playwright/test"
import {
  ACCESS_COOKIE,
  BASE_URL,
  CSRF_COOKIE,
  REFRESH_COOKIE,
  readStackState,
  requiredString,
  type TenantState,
} from "./real-stack-journey"
import {
  API_URL,
  apiRequest,
  authValidateWithExpectedOrg,
  clearAuthFreezeMarker,
  closeSession,
  cookieFlags,
  decodeAccessClaims,
  decodeJwtHeader,
  errorCodeOf,
  fetchMe,
  hasPermissionBit,
  loginTenant,
  logoutSession,
  markAuthFrozen,
  readLifecycleToken,
  readSessionPublicKey,
  recordScenario,
  recordTestOutcome,
  refreshSession,
  responseCookieValue,
  sessionCookieHeader,
  setCookieFor,
  setEvidenceBase,
  sourceIdentity,
  verifyAccessTokenRs256,
  writeEvidence,
  type ApiResponse,
  type AuthSession,
  type NonDevStackState,
} from "./real-auth-session"

/**
 * The real non-development, Auth-owned operator session, end to end.
 *
 * `IBEX_REAL_PROFILE=nondev` boots staging AuthService and API. AuthService
 * issues RS256 session pairs over TLS gRPC; the API verifies every session by
 * calling AuthService, not by a local HMAC. This file proves login, rotation,
 * replay revocation, logout revocation, two-organisation isolation (including
 * the lifecycle org fence), and fail-closed behaviour when AuthService is frozen.
 *
 * Every test logs in fresh, so AuthService mints a new family each time. Replay,
 * logout and the auth-down leg are sent to the API directly over Node `https`;
 * going through the BFF would let its rotation cache mask a replayed refresh.
 *
 * Nothing here prints a token, cookie, PAT, key or DSN. Token values are
 * compared as booleans; the evidence file carries statuses, error codes, org
 * ids and the permission mask only.
 */

const PERMISSION_OPERATOR_METADATA_READ = 19
const PERMISSION_SECRET_USE = 45

// The stable IBEX envelope for a domain error. A 404 that carries any other key
// (for example a `detail` with `content_tokens`) is not the refusal under test.
const ERROR_ENVELOPE_KEYS = ["code", "docs_url", "message", "request_id", "timestamp"]

function containsNumber(value: unknown, target: number): boolean {
  if (typeof value === "number") return value === target
  if (Array.isArray(value)) return value.some((item) => containsNumber(item, target))
  if (value !== null && typeof value === "object") {
    return Object.values(value as Record<string, unknown>).some((item) =>
      containsNumber(item, target),
    )
  }
  return false
}

function stack(): NonDevStackState & { tenants: TenantState[] } {
  return readStackState() as unknown as NonDevStackState & { tenants: TenantState[] }
}

function tenants(): [TenantState, TenantState] {
  const [alpha, beta] = stack().tenants
  return [alpha, beta]
}

async function waitForOk(access: string, timeoutMs: number): Promise<ApiResponse> {
  const deadline = Date.now() + timeoutMs
  let last = await fetchMe(access, 10_000)
  while (last.status !== 200 && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 500))
    last = await fetchMe(access, 10_000)
  }
  return last
}

type BffContextProbe = {
  status: number
  text: string
  json: unknown
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object"
    ? (value as Record<string, unknown>)
    : undefined
}

function jsonOrUndefined(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

/** Call the same BFF route before, during and after the Auth freeze. */
async function probeBffContext(session: AuthSession): Promise<BffContextProbe> {
  const response = await session.context.request.get("/api/operator/context")
  const text = await response.text()
  return { status: response.status(), text, json: jsonOrUndefined(text) }
}

async function waitForBffOk(session: AuthSession, timeoutMs: number): Promise<BffContextProbe> {
  const deadline = Date.now() + timeoutMs
  let last = await probeBffContext(session)
  while (last.status !== 200 && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 500))
    last = await probeBffContext(session)
  }
  return last
}

test.beforeAll(() => {
  const identity = sourceIdentity()
  setEvidenceBase({
    profile: "nondev",
    environment: "staging",
    commit: identity.commit,
    sourceIdentity: identity,
    generatedAt: new Date().toISOString(),
    baseURL: BASE_URL,
    apiOrigin: API_URL,
  })
  // Persist the identity even if the first scenario fails before recording.
  writeEvidence()
})

test.afterEach(() => {
  const info = test.info()
  if (info.error !== undefined || info.status !== info.expectedStatus) {
    recordTestOutcome(info.title)
  }
})

test.afterAll(() => {
  writeEvidence()
})

test("S1 login mints an Auth-owned RS256 session with Secure cookies", async ({ browser }) => {
  test.setTimeout(300_000)
  const [alpha, beta] = tenants()
  setEvidenceBase({ organizations: { alpha: alpha.orgId, beta: beta.orgId } })

  const session = await loginTenant(browser, alpha)
  try {
    const accessCookie = setCookieFor(session.setCookies, ACCESS_COOKIE)
    const refreshCookie = setCookieFor(session.setCookies, REFRESH_COOKIE)
    const csrfCookie = setCookieFor(session.setCookies, CSRF_COOKIE)
    const accessFlags = accessCookie ? cookieFlags(accessCookie) : undefined
    const refreshFlags = refreshCookie ? cookieFlags(refreshCookie) : undefined
    const csrfFlags = csrfCookie ? cookieFlags(csrfCookie) : undefined

    const me = await fetchMe(session.access)
    const meBody = me.json as { org_id?: string; provisional?: boolean }
    const claims = decodeAccessClaims(session.access)
    const permissions = Number(claims.permissions)
    const rs256 = verifyAccessTokenRs256(session.access, readSessionPublicKey())

    await test.step("the login response sets access, refresh and CSRF cookies", () => {
      expect(Boolean(accessCookie), "login set an access cookie").toBe(true)
      expect(Boolean(refreshCookie), "login set a refresh cookie").toBe(true)
      expect(Boolean(csrfCookie), "login set a CSRF cookie").toBe(true)
    })

    await test.step("the session cookies carry the intended flags", () => {
      expect(accessFlags?.httpOnly, "access cookie is HttpOnly").toBe(true)
      expect(accessFlags?.secure, "access cookie is Secure").toBe(true)
      expect(accessFlags?.sameSite, "access cookie is SameSite=lax").toBe("lax")
      expect(accessFlags?.path, "access cookie path").toBe("/")
      expect(refreshFlags?.httpOnly, "refresh cookie is HttpOnly").toBe(true)
      expect(refreshFlags?.secure, "refresh cookie is Secure").toBe(true)
      expect(refreshFlags?.sameSite, "refresh cookie is SameSite=lax").toBe("lax")
      expect(csrfFlags?.httpOnly, "CSRF cookie is JS-readable").toBe(false)
      expect(csrfFlags?.secure, "CSRF cookie is Secure").toBe(true)
    })

    await test.step("an authenticated read is Auth-verified and not provisional", () => {
      expect(me.status, "GET /me status").toBe(200)
      expect(meBody.provisional, "GET /me provisional").toBe(false)
      expect(meBody.org_id, "GET /me org").toBe(alpha.orgId)
    })

    await test.step("the access token verifies as RS256 against the fixture public key", () => {
      expect(rs256, "RS256 signature verifies").toBe(true)
      expect(decodeJwtHeader(session.access).alg, "JWT alg").toBe("RS256")
    })

    await test.step("the observed org and permission mask are asserted", () => {
      expect(claims.org_id, "session org claim").toBe(alpha.orgId)
      expect(Number.isInteger(permissions), "permission mask is an integer").toBe(true)
      expect(permissions > 0, "permission mask is non-zero").toBe(true)
      expect(
        hasPermissionBit(permissions, PERMISSION_OPERATOR_METADATA_READ),
        "operator metadata read bit is set",
      ).toBe(true)
      expect(hasPermissionBit(permissions, PERMISSION_SECRET_USE), "secret use bit is set").toBe(true)
    })

    setEvidenceBase({ permissionMask: permissions })
    recordScenario("s1_login", {
      loginStatus: 200,
      accessCookieSet: Boolean(accessCookie),
      refreshCookieSet: Boolean(refreshCookie),
      csrfCookieSet: Boolean(csrfCookie),
      accessHttpOnly: accessFlags?.httpOnly,
      accessSecure: accessFlags?.secure,
      accessSameSite: accessFlags?.sameSite,
      csrfHttpOnly: csrfFlags?.httpOnly,
      meStatus: me.status,
      provisional: meBody.provisional,
      orgMatches: meBody.org_id === alpha.orgId,
      rs256Verified: rs256,
      permissions,
    })
  } finally {
    await closeSession(session)
  }
})

test("S2 rotation returns a new pair and the new access reads", async ({ browser }) => {
  test.setTimeout(300_000)
  const [alpha] = tenants()
  const session = await loginTenant(browser, alpha)
  try {
    const rotated = await refreshSession(session)
    const newAccess = responseCookieValue(rotated.headers, ACCESS_COOKIE)
    const newRefresh = responseCookieValue(rotated.headers, REFRESH_COOKIE)
    const newAccessValue = requiredString(newAccess, "refresh set no access cookie")
    const me = await fetchMe(newAccessValue)
    const accessRotated = newAccess !== undefined && newAccess !== session.access
    const refreshRotated = newRefresh !== undefined && newRefresh !== session.refresh

    await test.step("refresh returns a rotated access and refresh pair", () => {
      expect(rotated.status, "POST /refresh status").toBe(200)
      expect(Boolean(newAccess), "refresh set an access cookie").toBe(true)
      expect(Boolean(newRefresh), "refresh set a refresh cookie").toBe(true)
      expect(accessRotated, "access value rotated").toBe(true)
      expect(refreshRotated, "refresh value rotated").toBe(true)
    })

    await test.step("the rotated access reads successfully", () => {
      expect(me.status, "GET /me with rotated access").toBe(200)
    })

    // Deliberately not asserted: AuthService's RefreshPair keeps the previous
    // access valid until its expiry; only the refresh JTI is consumed.
    recordScenario("s2_rotation", {
      refreshStatus: rotated.status,
      newAccessReads: me.status,
      accessRotated,
      refreshRotated,
    })
  } finally {
    await closeSession(session)
  }
})

test("S3 replaying a consumed refresh revokes the family; the control survives", async ({
  browser,
}) => {
  test.setTimeout(300_000)
  const [alpha] = tenants()
  const replayFamily = await loginTenant(browser, alpha)
  const controlFamily = await loginTenant(browser, alpha)
  try {
    const first = await refreshSession(replayFamily)
    const replayAccess = requiredString(
      responseCookieValue(first.headers, ACCESS_COOKIE),
      "first refresh set no access cookie",
    )
    const replayRefresh = requiredString(
      responseCookieValue(first.headers, REFRESH_COOKIE),
      "first refresh set no refresh cookie",
    )
    const replayCsrf = responseCookieValue(first.headers, CSRF_COOKIE) ?? replayFamily.csrf
    // Assert the rotated pair is actually usable before the replay: a rotation
    // that returns unusable credentials must not pass on the refusal alone.
    const firstAccessRead = await fetchMe(replayAccess)
    const replay = await refreshSession({
      refresh: replayFamily.refresh,
      csrf: replayFamily.csrf,
    })
    const revokedAccessRead = await fetchMe(replayAccess)
    const descendantRefresh = await refreshSession({
      refresh: replayRefresh,
      csrf: replayCsrf,
    })
    const controlRead = await fetchMe(controlFamily.access)
    const accessRotated = replayAccess !== replayFamily.access
    const refreshRotated = replayRefresh !== replayFamily.refresh
    const familiesDistinct = replayFamily.refresh !== controlFamily.refresh

    await test.step("the first refresh of family R is the positive control", () => {
      expect(first.status, "first refresh of family R").toBe(200)
      expect(Boolean(replayAccess), "first refresh set an access cookie").toBe(true)
      expect(Boolean(replayRefresh), "first refresh set a refresh cookie").toBe(true)
      expect(accessRotated, "rotated access differs from the login access").toBe(true)
      expect(refreshRotated, "rotated refresh differs from the login refresh").toBe(true)
      expect(firstAccessRead.status, "rotated access reads before the replay").toBe(200)
    })

    await test.step("replaying the consumed refresh is 401 INVALID_TOKEN", () => {
      expect(replay.status, "replayed refresh status").toBe(401)
      expect(errorCodeOf(replay.json), "replayed refresh error code").toBe("INVALID_TOKEN")
    })

    await test.step("family R's rotated access is revoked after the replay", () => {
      expect(revokedAccessRead.status, "revoked access status").toBe(401)
      expect(errorCodeOf(revokedAccessRead.json), "revoked access error code").toBe("INVALID_TOKEN")
    })

    await test.step("family R's rotated refresh is revoked after the replay", () => {
      expect(descendantRefresh.status, "revoked refresh status").toBe(401)
      expect(errorCodeOf(descendantRefresh.json), "revoked refresh error code").toBe(
        "INVALID_TOKEN",
      )
    })

    await test.step("the independent control family still reads", () => {
      expect(controlRead.status, "control family read").toBe(200)
    })

    recordScenario("s3_replay", {
      firstRefreshStatus: first.status,
      firstAccessReadStatus: firstAccessRead.status,
      accessRotated,
      refreshRotated,
      replayStatus: replay.status,
      replayCode: errorCodeOf(replay.json),
      revokedAccessStatus: revokedAccessRead.status,
      revokedAccessCode: errorCodeOf(revokedAccessRead.json),
      descendantRefreshStatus: descendantRefresh.status,
      descendantRefreshCode: errorCodeOf(descendantRefresh.json),
      controlStatus: controlRead.status,
      familiesDistinct,
    })
  } finally {
    await closeSession(replayFamily)
    await closeSession(controlFamily)
  }
})

test("S4 logout revokes the family; the earlier access, rotated access and refresh are refused", async ({
  browser,
}) => {
  test.setTimeout(300_000)
  const [alpha] = tenants()
  const logoutFamily = await loginTenant(browser, alpha)
  const controlFamily = await loginTenant(browser, alpha)
  try {
    const earlierAccess = logoutFamily.access
    const rotated = await refreshSession(logoutFamily)
    const rotatedAccess = requiredString(
      responseCookieValue(rotated.headers, ACCESS_COOKIE),
      "logout family refresh set no access cookie",
    )
    const rotatedRefresh = requiredString(
      responseCookieValue(rotated.headers, REFRESH_COOKIE),
      "logout family refresh set no refresh cookie",
    )
    const rotatedCsrf = responseCookieValue(rotated.headers, CSRF_COOKIE) ?? logoutFamily.csrf

    // Rotation does not invalidate the earlier access before its expiry; this
    // proof asserts that accepted rule, then logs out the same family.
    const rotatedAccessRead = await fetchMe(rotatedAccess)
    const earlierAccessBeforeLogout = await fetchMe(earlierAccess)
    const logout = await logoutSession({
      ...logoutFamily,
      access: rotatedAccess,
      refresh: rotatedRefresh,
      csrf: rotatedCsrf,
    })

    const earlierAccessAfterLogout = await fetchMe(earlierAccess)
    const rotatedAccessAfterLogout = await fetchMe(rotatedAccess)
    const descendantRefresh = await refreshSession({
      refresh: rotatedRefresh,
      csrf: rotatedCsrf,
    })
    const controlRead = await fetchMe(controlFamily.access)
    const familiesDistinct = logoutFamily.refresh !== controlFamily.refresh

    await test.step("the refresh rotates the logout family and both access tokens read", () => {
      expect(rotated.status, "logout family refresh status").toBe(200)
      expect(rotatedAccessRead.status, "rotated access reads before logout").toBe(200)
      expect(
        earlierAccessBeforeLogout.status,
        "earlier access still reads after ordinary rotation",
      ).toBe(200)
    })

    await test.step("logout of the rotated family succeeds", () => {
      expect(logout.status, "logout status").toBe(200)
    })

    await test.step("the earlier access is refused after logout", () => {
      expect(earlierAccessAfterLogout.status, "earlier access status").toBe(401)
      expect(
        errorCodeOf(earlierAccessAfterLogout.json),
        "earlier access error code",
      ).toBe("INVALID_TOKEN")
    })

    await test.step("the rotated access is refused after logout", () => {
      expect(rotatedAccessAfterLogout.status, "rotated access status").toBe(401)
      expect(errorCodeOf(rotatedAccessAfterLogout.json), "rotated access error code").toBe(
        "INVALID_TOKEN",
      )
    })

    await test.step("the current descendant refresh is refused after logout", () => {
      expect(descendantRefresh.status, "descendant refresh status").toBe(401)
      expect(
        errorCodeOf(descendantRefresh.json),
        "descendant refresh error code",
      ).toBe("INVALID_TOKEN")
    })

    await test.step("the independent control family still reads", () => {
      expect(controlRead.status, "control family read").toBe(200)
    })

    recordScenario("s4_logout", {
      preLogoutRotatedAccessStatus: rotatedAccessRead.status,
      preLogoutEarlierAccessStatus: earlierAccessBeforeLogout.status,
      logoutStatus: logout.status,
      earlierAccessStatus: earlierAccessAfterLogout.status,
      earlierAccessCode: errorCodeOf(earlierAccessAfterLogout.json),
      rotatedAccessStatus: rotatedAccessAfterLogout.status,
      rotatedAccessCode: errorCodeOf(rotatedAccessAfterLogout.json),
      descendantRefreshStatus: descendantRefresh.status,
      descendantRefreshCode: errorCodeOf(descendantRefresh.json),
      controlStatus: controlRead.status,
      familiesDistinct,
    })
  } finally {
    await closeSession(logoutFamily)
    await closeSession(controlFamily)
  }
})

test("S5 two organisations read their own records and the lifecycle org fence refuses a mismatch", async ({
  browser,
}) => {
  test.setTimeout(300_000)
  const [alpha, beta] = tenants()
  const alphaSession = await loginTenant(browser, alpha)
  const betaSession = await loginTenant(browser, beta)
  try {
    const ownAlpha = await apiRequest(`/v1/operator/memories/${alpha.memoryId}`, {
      cookie: sessionCookieHeader({ access: alphaSession.access }),
    })
    const ownBeta = await apiRequest(`/v1/operator/memories/${beta.memoryId}`, {
      cookie: sessionCookieHeader({ access: betaSession.access }),
    })
    const foreign = await apiRequest(`/v1/operator/memories/${beta.memoryId}`, {
      cookie: sessionCookieHeader({ access: alphaSession.access }),
    })

    const rotated = await refreshSession(alphaSession)
    const rotatedAccess = requiredString(
      responseCookieValue(rotated.headers, ACCESS_COOKIE),
      "alpha refresh set no access cookie",
    )
    const rotatedClaims = decodeAccessClaims(rotatedAccess)
    const meAfterRefresh = await fetchMe(rotatedAccess)
    const meAfterRefreshBody = meAfterRefresh.json as { org_id?: string }

    // Control with the correct expected org, immediately before the mismatch.
    // A missing or duplicated x-ibex-expected-org also returns 7, so only a 0
    // here proves the refusal below came from the org comparison and not from a
    // dropped header.
    const fenceControl = await authValidateWithExpectedOrg({
      accessToken: rotatedAccess,
      expectedOrg: alpha.orgId,
      lifecycleToken: readLifecycleToken(alpha.key),
    })
    const fence = await authValidateWithExpectedOrg({
      accessToken: rotatedAccess,
      expectedOrg: beta.orgId,
      lifecycleToken: readLifecycleToken(beta.key),
    })
    const alphaControl = await fetchMe(rotatedAccess)
    const betaControl = await fetchMe(betaSession.access)

    const foreignIdentifiers = [
      beta.orgId,
      beta.userId,
      beta.agentId,
      beta.agentSlug,
      beta.name,
      beta.slug,
      beta.sessionId,
      beta.sessionExternalId,
      beta.memoryId,
    ]
    const leaked = foreignIdentifiers.filter((identifier) => foreign.text.includes(identifier))
    const foreignError =
      foreign.json !== null && typeof foreign.json === "object"
        ? (foreign.json as { error?: Record<string, unknown> }).error
        : undefined
    const foreignErrorKeys =
      foreignError !== null && typeof foreignError === "object"
        ? Object.keys(foreignError).sort()
        : []
    // The seeder writes `len(name.split()) + 6`; it must not surface in a refusal.
    const betaContentTokens = beta.name.trim().split(/\s+/).length + 6

    await test.step("both organisations read their own memory record", () => {
      expect(ownAlpha.status, "alpha own record").toBe(200)
      expect(ownBeta.status, "beta own record").toBe(200)
    })

    await test.step("a foreign record is 404 NOT_FOUND with the exact envelope and no foreign data", () => {
      expect(foreign.status, "foreign record status").toBe(404)
      expect(errorCodeOf(foreign.json), "foreign record error code").toBe("NOT_FOUND")
      // The key set is exact, so an added `detail` carrying seeded values fails.
      expect(foreignErrorKeys, "foreign refusal envelope keys").toEqual(ERROR_ENVELOPE_KEYS)
      // Assert the count, not the list: a failure must never print an
      // identifier from the other organisation.
      expect(leaked.length, "foreign identifiers found in the refusal body").toBe(0)
      expect(
        Object.prototype.hasOwnProperty.call(foreignError ?? {}, "content_tokens"),
        "foreign refusal carries a token count field",
      ).toBe(false)
      expect(
        containsNumber(foreign.json, betaContentTokens),
        "foreign refusal carries the seeded token count",
      ).toBe(false)
    })

    await test.step("a refresh keeps the organisation", () => {
      expect(rotated.status, "alpha refresh status").toBe(200)
      expect(rotatedClaims.org_id, "rotated access org claim").toBe(alpha.orgId)
      expect(meAfterRefresh.status, "rotated access /me").toBe(200)
      expect(meAfterRefreshBody.org_id, "/me org after refresh").toBe(alpha.orgId)
    })

    await test.step("a lifecycle call with the correct expected org is accepted", () => {
      expect(fenceControl.status, "gRPC status for the correct expected org").toBe(0)
    })

    await test.step("a lifecycle call presenting A's access with B's expected org is refused", () => {
      expect(fence.status, "gRPC status for the wrong expected org").toBe(7)
    })

    await test.step("both positive controls survive the refused lifecycle call", () => {
      expect(alphaControl.status, "alpha control read").toBe(200)
      expect(betaControl.status, "beta control read").toBe(200)
    })

    recordScenario("s5_two_orgs", {
      alphaOwnStatus: ownAlpha.status,
      betaOwnStatus: ownBeta.status,
      foreignStatus: foreign.status,
      foreignCode: errorCodeOf(foreign.json),
      foreignLeak: leaked.length > 0,
      refreshOrgPreserved: rotatedClaims.org_id === alpha.orgId,
      fenceCorrectOrgStatus: fenceControl.status,
      fenceWrongOrgStatus: fence.status,
      lifecycleMismatchGrpcStatus: fence.status,
      alphaControlStatus: alphaControl.status,
      betaControlStatus: betaControl.status,
    })
  } finally {
    await closeSession(alphaSession)
    await closeSession(betaSession)
  }
})

test("S6 a frozen AuthService fails closed with SERVICE_DEGRADED and recovers", async ({
  browser,
}) => {
  test.setTimeout(300_000)
  const state = stack()
  const [alpha] = tenants()
  const authPid = state.authPid

  const session = await loginTenant(browser, alpha)
  try {
    const pre = await fetchMe(session.access)
    const bffBefore = await probeBffContext(session)
    const bffBeforeBody = asRecord(bffBefore.json)
    const bffBeforeKeys = bffBeforeBody ? Object.keys(bffBeforeBody).sort() : []

    await test.step("the fixture published the Auth pid and both surfaces read before the freeze", () => {
      expect(typeof authPid, "fixture published the Auth server pid").toBe("number")
      expect(pre.status, "pre-freeze direct read").toBe(200)
      expect(bffBefore.status, "pre-freeze BFF context status").toBe(200)
      expect(bffBeforeBody?.schema_version, "pre-freeze BFF context schema").toBe(
        "operator.context.v1",
      )
      expect(bffBeforeBody?.org_name, "pre-freeze BFF context org name").toBe(alpha.name)
      expect(bffBeforeBody?.org_slug, "pre-freeze BFF context org slug").toBe(alpha.slug)
    })
    if (typeof authPid !== "number" || authPid <= 0) {
      throw new Error("the nondev fixture did not publish a usable Auth server pid; S6 cannot freeze Auth")
    }

    // Record the pid before the uncatchable stop, so a hard kill in the freeze
    // window leaves proof for the next fixture start to resume.
    markAuthFrozen(authPid)
    process.kill(authPid, "SIGSTOP")
    let direct: ApiResponse | undefined
    let bffDuring: BffContextProbe | undefined
    let bffDuringCode: string | undefined
    try {
      direct = await fetchMe(session.access, 20_000)
      bffDuring = await probeBffContext(session)
      bffDuringCode = errorCodeOf(bffDuring.json)
      if (bffDuringCode === undefined) {
        bffDuringCode = ["SERVICE_DEGRADED", "OPERATOR_API_UNREACHABLE"].find((code) =>
          bffDuring?.text.includes(code),
        )
      }
    } finally {
      process.kill(authPid, "SIGCONT")
      clearAuthFreezeMarker()
    }

    const recovered = await waitForOk(session.access, 20_000)
    const bffRecovered = await waitForBffOk(session, 20_000)
    const bffRecoveredBody = asRecord(bffRecovered.json)

    await test.step("the direct API read fails closed, not 200/401/403/404", () => {
      expect(direct?.status, "frozen direct read status").toBe(503)
      expect(errorCodeOf(direct?.json), "frozen direct read code").toBe("SERVICE_DEGRADED")
    })

    await test.step("the same BFF context route is 503 during the freeze", () => {
      expect(bffDuring?.status, "frozen BFF status").toBe(503)
      expect(["SERVICE_DEGRADED", "OPERATOR_API_UNREACHABLE"], "frozen BFF code").toContain(
        bffDuringCode,
      )
    })

    await test.step("the direct API and the same BFF route recover with the tenant org", () => {
      expect(recovered.status, "post-recovery direct read").toBe(200)
      expect(bffRecovered.status, "post-recovery BFF status").toBe(200)
      expect(bffRecoveredBody?.schema_version, "post-recovery BFF schema").toBe(
        "operator.context.v1",
      )
      expect(bffRecoveredBody?.org_name, "post-recovery BFF org name").toBe(alpha.name)
      expect(bffRecoveredBody?.org_slug, "post-recovery BFF org slug").toBe(alpha.slug)
    })

    recordScenario("s6_auth_unavailable", {
      preFreezeDirectStatus: pre.status,
      preFreezeBffStatus: bffBefore.status,
      preFreezeBffSchemaVersion: bffBeforeBody?.schema_version,
      preFreezeBffOrgNameMatches: bffBeforeBody?.org_name === alpha.name,
      preFreezeBffOrgSlugMatches: bffBeforeBody?.org_slug === alpha.slug,
      preFreezeBffShape: bffBeforeKeys,
      frozenDirectStatus: direct?.status,
      frozenDirectCode: errorCodeOf(direct?.json),
      frozenBffStatus: bffDuring?.status,
      frozenBffCode: bffDuringCode,
      recoveredDirectStatus: recovered.status,
      recoveredBffStatus: bffRecovered.status,
      recoveredBffSchemaVersion: bffRecoveredBody?.schema_version,
      recoveredBffOrgNameMatches: bffRecoveredBody?.org_name === alpha.name,
      recoveredBffOrgSlugMatches: bffRecoveredBody?.org_slug === alpha.slug,
      realTransportFailure: direct?.status === 503,
    })
  } finally {
    await closeSession(session)
  }
})
