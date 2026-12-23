import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import loginHandler from "../server/api/operator/session/login.post"
import {
  OperatorLoginRedirect,
  callOperatorSession,
  fetchOperatorJson,
  resetRotationCache,
  toHttpError,
} from "../server/utils/operator/http"
import {
  API_ORIGIN,
  errorEnvelope,
  eventWithBody,
  fakeEvent,
  headerValue,
  mappedHttpError,
  stubFetch,
  upstream,
} from "./session-bff-harness"

const ORG_ID = "00000000-0000-4000-8000-000000000001"

beforeEach(() => {
  vi.stubEnv("IBEX_OPERATOR_API_ORIGIN", API_ORIGIN)
  vi.stubGlobal("useRuntimeConfig", () => ({ operatorApiOrigin: "" }))
  // A rotation is retained per refresh-token hash for 10s of wall-clock time.
  // Without this reset, a case that rotates would serve its access value to the
  // next case that reuses the same token.
  resetRotationCache()
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe("BFF error envelope fallback", () => {
  it("maps a 401 with a partial envelope to the stable unauthenticated error", async () => {
    const { event, res } = fakeEvent({
      url: "/api/operator/overview",
      headers: { accept: "application/json", cookie: "ibex_session=expired" },
    })
    stubFetch(() =>
      upstream(
        { error: { code: "INVALID_SESSION", message: "Session required" } },
        { status: 401 },
      ),
    )

    const httpError = await mappedHttpError(() =>
      fetchOperatorJson(event, "overview", (value) => value),
    )

    expect(httpError).toMatchObject({
      statusCode: 401,
      data: {
        error: {
          code: "UNAUTHENTICATED",
          message: "Operator session required",
        },
      },
    })
    expect(res.getHeader("location")).toBeUndefined()
  })

  it("maps a 401 with a non-object error body to the stable unauthenticated error", async () => {
    const { event } = fakeEvent({
      url: "/api/operator/overview",
      headers: { accept: "application/json", cookie: "ibex_session=expired" },
    })
    stubFetch(() => upstream("not an error envelope", { status: 401 }))

    const httpError = await mappedHttpError(() =>
      fetchOperatorJson(event, "overview", (value) => value),
    )

    expect(httpError).toMatchObject({
      statusCode: 401,
      data: {
        error: {
          code: "UNAUTHENTICATED",
          message: "Operator session required",
        },
      },
    })
  })

  it("maps a non-401 partial envelope to the stable API request error", async () => {
    const { event } = fakeEvent({
      url: "/api/operator/overview",
      headers: { accept: "application/json", cookie: "ibex_session=valid" },
    })
    stubFetch(() =>
      upstream(
        { error: { code: "SERVICE_DEGRADED", message: "unavailable" } },
        { status: 503 },
      ),
    )

    const httpError = await mappedHttpError(() =>
      fetchOperatorJson(event, "overview", (value) => value),
    )

    expect(httpError).toMatchObject({
      statusCode: 503,
      data: {
        error: {
          code: "API_REQUEST_FAILED",
          message: "Operator API request failed",
        },
      },
    })
  })

  it("maps a session action partial envelope to SESSION_REQUEST_FAILED", async () => {
    const { event } = fakeEvent({
      url: "/logout",
      headers: {
        cookie: "ibex_session=stale; ibex_csrf=csrf-value",
        "x-csrf-token": "csrf-value",
      },
    })
    stubFetch(() =>
      upstream(
        { error: { code: "CSRF_FAILED", message: "CSRF token rejected" } },
        { status: 403 },
      ),
    )

    await expect(callOperatorSession(event, "logout")).rejects.toMatchObject({
      status: 403,
      code: "SESSION_REQUEST_FAILED",
      message: "Operator session request failed",
      requestId: null,
    })
  })
})

describe("BFF 401 page-load handling", () => {
  it("redirects a document request to /login with the original path", async () => {
    const { event, res } = fakeEvent({
      url: "/explore?limit=10",
      headers: { accept: "text/html,application/xhtml+xml" },
    })
    stubFetch(() => upstream(errorEnvelope("INVALID_SESSION", "Session required"), { status: 401 }))

    await expect(
      fetchOperatorJson(event, "traces", (value) => value),
    ).rejects.toBeInstanceOf(OperatorLoginRedirect)

    expect(res.statusCode).toBe(302)
    expect(headerValue(res.getHeader("location"))).toBe(
      `/login?next=${encodeURIComponent("/explore?limit=10")}`,
    )
  })

  it("returns 401 to a data fetch without refreshing when there is no refresh cookie", async () => {
    // Fail closed: no data and no invented payload. With nothing to rotate, the
    // API must not be asked to refresh. A data caller gets 401 rather than a
    // redirect, because a followed redirect would hand it the login page as a
    // 200 body and `useAsyncData` would store that HTML as operator data.
    const { event, res } = fakeEvent({
      url: "/api/operator/overview",
      headers: { accept: "application/json", cookie: "ibex_session=expired" },
    })
    const fetchMock = stubFetch(() =>
      upstream(errorEnvelope("INVALID_SESSION", "Session required"), { status: 401 }),
    )

    let httpError: unknown
    try {
      await fetchOperatorJson(event, "overview", (value) => value)
    } catch (error) {
      try {
        toHttpError(error)
      } catch (mapped) {
        httpError = mapped
      }
    }

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(httpError).toMatchObject({
      statusCode: 401,
      data: { error: { code: "INVALID_SESSION" } },
    })
    // No redirect was written: the caller decides how to show the sign-in state.
    expect(res.getHeader("location")).toBeUndefined()
  })

  it("returns 401 to an internal data read that carries no Accept header", async () => {
    // Nitro's `event.fetch` does not forward the outer document's Accept (h3
    // drops it in `getProxyRequestHeaders`), so an SSR data read arrives with no
    // Accept at all. It must not be mistaken for a document navigation.
    const { event, res } = fakeEvent({
      url: "/api/operator/overview",
      headers: { cookie: "ibex_session=expired" },
    })
    stubFetch(() =>
      upstream(errorEnvelope("INVALID_SESSION", "Session required"), { status: 401 }),
    )

    const httpError = await mappedHttpError(() =>
      fetchOperatorJson(event, "overview", (value) => value),
    )

    expect(httpError).toMatchObject({ statusCode: 401 })
    expect(res.getHeader("location")).toBeUndefined()
  })

  it("returns 401 to a non-GET request even when it accepts HTML", async () => {
    // Only a GET document navigation is redirected; a POST that accepts HTML is
    // still a data caller and must see the status, not a followed login page.
    const { event, res } = fakeEvent({
      url: "/api/operator/overview",
      headers: { accept: "text/html", cookie: "ibex_session=expired" },
    })
    event.node.req.method = "POST"
    stubFetch(() =>
      upstream(errorEnvelope("INVALID_SESSION", "Session required"), { status: 401 }),
    )

    const httpError = await mappedHttpError(() =>
      fetchOperatorJson(event, "overview", (value) => value),
    )

    expect(httpError).toMatchObject({ statusCode: 401 })
    expect(res.getHeader("location")).toBeUndefined()
  })
})

describe("login body guard", () => {
  it("rejects an absent Content-Length by design, before reading the body", async () => {
    // A chunked request can omit the header entirely. The header check refuses
    // that shape rather than reading an unbounded stream, so this test covers
    // the header policy and never reaches the byte counter below.
    const { event } = eventWithBody({
      body: `{"pat":"${"x".repeat(9_000)}"}`,
      headers: { "content-type": "application/json" },
    })

    await expect(loginHandler(event)).rejects.toMatchObject({
      statusCode: 413,
      data: { error: { code: "PAYLOAD_TOO_LARGE" } },
    })
  })

  it("rejects a body larger than its declared Content-Length (the capped reader)", async () => {
    // The declared length passes the header check, so only the byte counter in
    // `readCappedRawBody` can produce this 413. Remove that reader and the 9000
    // bytes parse as JSON, the PAT length check answers 400, and this fails.
    const { event } = eventWithBody({
      body: `{"pat":"${"x".repeat(9_000)}"}`,
      headers: { "content-type": "application/json", "content-length": "10" },
    })

    await expect(loginHandler(event)).rejects.toMatchObject({
      statusCode: 413,
      data: { error: { code: "PAYLOAD_TOO_LARGE" } },
    })
  })

  it("rejects a non-JSON content type with 415", async () => {
    const body = JSON.stringify({ pat: "ibex_pat_123456789" })
    const { event } = eventWithBody({
      body,
      headers: { "content-type": "text/plain", "content-length": String(Buffer.byteLength(body)) },
    })

    await expect(loginHandler(event)).rejects.toMatchObject({
      statusCode: 415,
      data: { error: { code: "UNSUPPORTED_MEDIA_TYPE" } },
    })
  })

  it("rejects a form-encoded login even when Origin is absent (login CSRF)", async () => {
    // A cross-site HTML form can omit Origin but cannot send application/json
    // without a CORS preflight; the content-type check is what closes that path.
    const body = "pat=ibex_pat_123456789"
    const { event } = eventWithBody({
      body,
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        "content-length": String(Buffer.byteLength(body)),
      },
    })

    await expect(loginHandler(event)).rejects.toMatchObject({ statusCode: 415 })
  })

  it("accepts a valid JSON body and forwards the PAT", async () => {
    const body = JSON.stringify({ pat: "ibex_pat_123456789" })
    const { event } = eventWithBody({
      body,
      headers: { "content-type": "application/json; charset=utf-8", "content-length": String(Buffer.byteLength(body)) },
    })
    const fetchMock = stubFetch(() =>
      upstream(
        { status: "ok", provisional: false, org_id: ORG_ID, csrf_token: "csrf-value" },
        { setCookie: ["ibex_session=access-token; Path=/; HttpOnly; Secure; SameSite=Lax"] },
      ),
    )

    const payload = await loginHandler(event)

    const [, init] = fetchMock.mock.calls[0]!
    expect(JSON.parse(String(init.body))).toEqual({ pat: "ibex_pat_123456789" })
    expect(payload).toEqual({ status: "ok", provisional: false, org_id: ORG_ID, csrf_token: "csrf-value" })
  })
})
