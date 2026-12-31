import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import activateHandler from "../server/api/operator/agents/[agentId]/activate.post"
import archiveHandler from "../server/api/operator/agents/[agentId]/archive.post"
import pauseHandler from "../server/api/operator/agents/[agentId]/pause.post"
import { toHttpError } from "../server/utils/operator/http"
import { mutateAgentLifecycle } from "../server/utils/operator/mutation"
import type { OperatorAgent } from "../shared/operator/contracts"
import {
  API_ORIGIN,
  CONSOLE_ORIGIN,
  errorEnvelope,
  eventWithBody,
  headerValue,
  stubFetch,
  upstream,
} from "./session-bff-harness"

const AGENT_ID = "33333333-3333-4333-8333-333333333333"
const CODE = "123456"
const PROOF = "step-up-proof-secret-value"
const CSRF = "csrf-header-value"

const AGENT: OperatorAgent = {
  id: AGENT_ID,
  slug: "support-agent",
  name: "Support Agent",
  description: "Answers customer questions.",
  status: "active",
  default_provider: "openai",
  default_model: "gpt-4.1",
  tags: ["prod"],
  total_sessions: 1,
  total_memories: 2,
  total_tokens_used: 30,
  last_active_at: "2026-09-26T17:00:00Z",
  created_at: "2026-09-26T17:00:00Z",
  updated_at: "2026-09-26T17:00:00Z",
}

function mutationEvent(options: {
  url?: string
  action?: string
  body?: string | null
  headers?: Record<string, string>
  agentId?: string
} = {}) {
  const body = options.body === undefined ? JSON.stringify({ code: CODE }) : options.body
  const headers: Record<string, string> = {
    host: "console.example",
    "x-forwarded-proto": "https",
    cookie: "ibex_session=access-token; ibex_refresh=refresh-token; ibex_csrf=csrf-cookie",
    "x-csrf-token": CSRF,
    origin: CONSOLE_ORIGIN,
    referer: `${CONSOLE_ORIGIN}/agents/${AGENT_ID}`,
    authorization: "Bearer ibex_pat_should_not_forward",
    "x-unrelated": "should-not-forward",
    ...options.headers,
  }
  if (body !== null) {
    headers["content-type"] = headers["content-type"] ?? "application/json"
    headers["content-length"] = String(Buffer.byteLength(body))
  }
  const fake = eventWithBody({
    url: options.url ?? `/api/operator/agents/${AGENT_ID}/${options.action ?? "pause"}`,
    body: body === null ? undefined : body,
    headers,
  })
  ;(fake.event.context as { params?: Record<string, string> }).params = {
    agentId: options.agentId ?? AGENT_ID,
  }
  return fake
}

function captureHttpError(run: () => Promise<unknown>): Promise<Record<string, unknown>> {
  return run().then(
    () => {
      throw new Error("expected the handler to reject")
    },
    (error) => {
      try {
        toHttpError(error)
      } catch (mapped) {
        return mapped as unknown as Record<string, unknown>
      }
      return error as Record<string, unknown>
    },
  )
}

beforeEach(() => {
  vi.stubEnv("IBEX_OPERATOR_API_ORIGIN", API_ORIGIN)
  vi.stubGlobal("useRuntimeConfig", () => ({ operatorApiOrigin: "" }))
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe("agent mutation BFF two-hop path", () => {
  it("issues step-up then applies the mutation with only allowed headers and cookies", async () => {
    const calls: Array<{ url: URL; init: RequestInit }> = []
    const fetchMock = stubFetch((target, init) => {
      calls.push({ url: target, init })
      if (target.pathname === "/v1/auth/step-up/session") {
        return upstream({ token: PROOF, expires_at: "2026-12-29T12:05:00Z" })
      }
      return upstream({ ...AGENT, status: "paused" })
    })
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => undefined)
    const { event, res } = mutationEvent({ headers: { "idempotency-key": "attempt-key-1" } })

    const result = await pauseHandler(event)

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(result).toMatchObject({ id: AGENT_ID, status: "paused" })
    expect(JSON.stringify(result)).not.toContain(PROOF)
    expect(JSON.stringify(result)).not.toContain(CODE)
    expect(JSON.stringify(result)).not.toContain("access-token")
    expect(logSpy).not.toHaveBeenCalled()
    expect(headerValue(res.getHeader("cache-control"))).toContain("no-store")
    expect(res.getHeader("set-cookie")).toBeUndefined()

    const [stepUp, mutation] = calls
    expect(stepUp?.url.origin).toBe(API_ORIGIN)
    expect(stepUp?.url.pathname).toBe("/v1/auth/step-up/session")
    expect(stepUp?.init.method).toBe("POST")
    const stepUpHeaders = stepUp?.init.headers as Headers
    expect(stepUpHeaders.get("cookie")).toBe("ibex_session=access-token; ibex_csrf=csrf-cookie")
    expect(stepUpHeaders.get("x-csrf-token")).toBe(CSRF)
    expect(stepUpHeaders.get("origin")).toBe(CONSOLE_ORIGIN)
    expect(stepUpHeaders.get("referer")).toBe(`${CONSOLE_ORIGIN}/agents/${AGENT_ID}`)
    expect(stepUpHeaders.get("authorization")).toBeNull()
    expect(stepUpHeaders.get("x-unrelated")).toBeNull()
    expect(stepUpHeaders.get("x-ibex-step-up")).toBeNull()
    expect(JSON.parse(String(stepUp?.init.body))).toEqual({
      action: "operator.agent.pause",
      code: CODE,
    })

    expect(mutation?.url.origin).toBe(API_ORIGIN)
    expect(mutation?.url.pathname).toBe(`/v1/operator/agents/${AGENT_ID}/pause`)
    expect(mutation?.init.method).toBe("POST")
    const mutationHeaders = mutation?.init.headers as Headers
    expect(mutationHeaders.get("cookie")).toBe("ibex_session=access-token; ibex_csrf=csrf-cookie")
    expect(mutationHeaders.get("x-csrf-token")).toBe(CSRF)
    expect(mutationHeaders.get("origin")).toBe(CONSOLE_ORIGIN)
    expect(mutationHeaders.get("x-ibex-step-up")).toBe(PROOF)
    expect(mutationHeaders.get("idempotency-key")).toBe("attempt-key-1")
    expect(mutationHeaders.get("authorization")).toBeNull()
    expect(mutation?.init.body).toBeUndefined()
  })

  it("accepts each allowlisted action literal on its route", async () => {
    stubFetch((target) =>
      target.pathname === "/v1/auth/step-up/session"
        ? upstream({ token: PROOF })
        : upstream(AGENT),
    )
    const active = mutationEvent({ action: "activate" })
    const archived = mutationEvent({ action: "archive" })
    await expect(activateHandler(active.event)).resolves.toMatchObject({ id: AGENT_ID })
    await expect(archiveHandler(archived.event)).resolves.toMatchObject({ id: AGENT_ID })
  })

  it("never calls the mutation when step-up is denied", async () => {
    const fetchMock = stubFetch(() =>
      upstream(errorEnvelope("PERMISSION_ELEVATION_DENIED", "invalid step-up code"), { status: 403 }),
    )
    const { event } = mutationEvent()

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 403,
      data: {
        error: {
          code: "PERMISSION_ELEVATION_DENIED",
          message: "invalid step-up code",
          request_id: "req-console-test",
        },
      },
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock.mock.calls[0]?.[0].toString()).toContain("/v1/auth/step-up/session")
  })

  it("does not refresh or retry a 401 mutation", async () => {
    const fetchMock = stubFetch((target) =>
      target.pathname === "/v1/auth/step-up/session"
        ? upstream({ token: PROOF })
        : upstream(errorEnvelope("INVALID_SESSION", "Session required"), { status: 401 }),
    )
    const { event } = mutationEvent()

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 401,
      data: { error: { code: "INVALID_SESSION", message: "Session required" } },
    })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls.some(([target]) => String(target).includes("/session/refresh"))).toBe(
      false,
    )
  })
})

describe("agent mutation BFF validation", () => {
  it("rejects a cross-origin request before any upstream call", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent({ headers: { origin: "https://evil.example" } })

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 403,
      data: { error: { code: "ORIGIN_REJECTED" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects a missing Origin header with valid cookies, CSRF, and body", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event, req } = mutationEvent()
    delete req.headers.origin

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 403,
      data: { error: { code: "ORIGIN_REJECTED" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("requires the CSRF header and never falls back to the CSRF cookie", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent({ headers: { "x-csrf-token": "" } })

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 400,
      data: { error: { code: "INVALID_REQUEST" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects an invalid agent id with 404 before any upstream call", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent({ agentId: "not-a-uuid" })

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 404,
      data: { error: { code: "NOT_FOUND", message: "Agent not found" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects an unsupported action in the helper before any upstream call", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent()

    await expect(mutateAgentLifecycle(event, AGENT_ID, "delete")).rejects.toMatchObject({
      statusCode: 400,
      data: { error: { code: "INVALID_REQUEST" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects a missing content type", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent({ headers: { "content-type": "text/plain" } })

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 415,
      data: { error: { code: "UNSUPPORTED_MEDIA_TYPE" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects an oversized declared body and never reads it upstream", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    const big = JSON.stringify({ code: "1".repeat(2000) })
    const { event } = mutationEvent({ body: big })

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 413,
      data: { error: { code: "PAYLOAD_TOO_LARGE" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects wrong types, extra keys, and non-six-digit codes", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    for (const body of [
      JSON.stringify({ code: 123456 }),
      JSON.stringify({ code: "12345" }),
      JSON.stringify({ code: "12345a" }),
      JSON.stringify({ code: "123456", extra: true }),
      JSON.stringify(["123456"]),
    ]) {
      const { event } = mutationEvent({ body })
      await expect(pauseHandler(event), body).rejects.toMatchObject({
        statusCode: 400,
        data: { error: { code: "INVALID_REQUEST" } },
      })
    }
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("rejects a malformed Idempotency-Key without calling upstream", async () => {
    const fetchMock = stubFetch(() => upstream(AGENT))
    for (const key of ["has space", "x".repeat(257), "semi;colon"]) {
      const { event } = mutationEvent({ headers: { "idempotency-key": key } })
      await expect(pauseHandler(event), key).rejects.toMatchObject({
        statusCode: 400,
        data: { error: { code: "INVALID_REQUEST" } },
      })
    }
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("refuses cleartext upstream with credentials before any fetch", async () => {
    vi.stubEnv("IBEX_OPERATOR_API_ORIGIN", "http://operator-api.internal:8010")
    const fetchMock = stubFetch(() => upstream(AGENT))
    const { event } = mutationEvent()

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 503,
      data: { error: { code: "API_ORIGIN_INSECURE" } },
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe("agent mutation BFF upstream error mapping", () => {
  const cases = [
    [400, "VALIDATION_ERROR", "invalid request"],
    [401, "INVALID_SESSION", "Session required"],
    [403, "PERMISSION_ELEVATION_DENIED", "invalid step-up code"],
    [404, "NOT_FOUND", "Agent not found"],
    [409, "AGENT_STATUS_CONFLICT", "status conflict"],
    [429, "RATE_LIMITED", "step-up attempt limit exceeded"],
    [503, "SERVICE_DEGRADED", "audit unavailable"],
  ] as const

  it.each(cases)("maps a %i answer on the mutation hop", async (status, code, message) => {
    stubFetch((target) =>
      target.pathname === "/v1/auth/step-up/session"
        ? upstream({ token: PROOF })
        : upstream(errorEnvelope(code, message), { status }),
    )
    const { event } = mutationEvent()

    const httpError = await captureHttpError(() => pauseHandler(event))
    expect(httpError).toMatchObject({
      statusCode: status,
      data: {
        error: {
          code,
          message,
          request_id: "req-console-test",
        },
      },
    })
  })

  it.each([
    [403, "PERMISSION_ELEVATION_DENIED", "invalid step-up code"],
    [429, "RATE_LIMITED", "step-up attempt limit exceeded"],
    [503, "SERVICE_DEGRADED", "auth unavailable"],
  ] as const)("maps a %i answer on the step-up hop", async (status, code, message) => {
    const fetchMock = stubFetch(() =>
      upstream(errorEnvelope(code, message), { status }),
    )
    const { event } = mutationEvent()

    const httpError = await captureHttpError(() => pauseHandler(event))
    expect(httpError).toMatchObject({
      statusCode: status,
      data: { error: { code, message, request_id: "req-console-test" } },
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it("maps an invalid mutation payload to 502 INVALID_UPSTREAM_PAYLOAD", async () => {
    stubFetch((target) =>
      target.pathname === "/v1/auth/step-up/session"
        ? upstream({ token: PROOF })
        : upstream({ not: "an agent" }),
    )
    const { event } = mutationEvent()

    await expect(pauseHandler(event)).rejects.toMatchObject({
      statusCode: 502,
      data: { error: { code: "INVALID_UPSTREAM_PAYLOAD" } },
    })
  })

  it("maps a step-up response without a token to 502 INVALID_UPSTREAM_PAYLOAD", async () => {
    const fetchMock = stubFetch(() => upstream({ expires_at: null }))
    const { event } = mutationEvent()

    const error = await pauseHandler(event).catch((caught: unknown) => caught)
    expect(error).toMatchObject({
      statusCode: 502,
      data: { error: { code: "INVALID_UPSTREAM_PAYLOAD" } },
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it("maps a step-up network failure to 503 STEP_UP_UNAVAILABLE", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed")
      }),
    )
    const { event } = mutationEvent()

    const httpError = await captureHttpError(() => pauseHandler(event))
    expect(httpError).toMatchObject({
      statusCode: 503,
      data: {
        error: {
          code: "STEP_UP_UNAVAILABLE",
          message: "Step-up verification is unavailable",
        },
      },
    })
  })

  it("maps a mutation network failure to 503 MUTATION_OUTCOME_UNKNOWN", async () => {
    let calls = 0
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        calls += 1
        if (calls === 1) return upstream({ token: PROOF })
        throw new TypeError("fetch failed")
      }),
    )
    const { event } = mutationEvent()

    const httpError = await captureHttpError(() => pauseHandler(event))
    expect(httpError).toMatchObject({
      statusCode: 503,
      data: {
        error: {
          code: "MUTATION_OUTCOME_UNKNOWN",
          message:
            "The change may have been applied. Reload the agent to confirm its status before trying again.",
        },
      },
    })
    expect(calls).toBe(2)
  })
})
