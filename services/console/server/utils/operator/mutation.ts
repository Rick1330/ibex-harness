import { createError, getCookie, getHeader, getRequestURL, type H3Event } from "h3"

import {
  ApiErrorSchema,
  OperatorAgentSchema,
  type OperatorAgent,
} from "~~/shared/operator/contracts"
import {
  OperatorUpstreamError,
  accessCookieName,
  configuredOrigin,
  csrfCookieName,
  readJsonBodyCapped,
} from "~~/server/utils/operator/http"

/**
 * The Console BFF agent lifecycle mutation path (P0-05).
 *
 * Only three fixed upstream targets exist: the session step-up issuance route
 * and one of the three agent lifecycle routes. No caller-supplied URL, origin,
 * or header reaches the upstream call. The browser's session is forwarded as
 * the access cookie plus the CSRF cookie, with the CSRF header required; the
 * refresh cookie, Authorization/PAT headers, and unrelated headers are never
 * forwarded. The TOTP code and the step-up proof stay server-side and are
 * neither logged nor returned.
 */

export const AGENT_MUTATION_ACTIONS = ["activate", "pause", "archive"] as const
export type AgentMutationAction = (typeof AGENT_MUTATION_ACTIONS)[number]

const AGENT_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const TOTP_CODE_RE = /^[0-9]{6}$/
const MAX_MUTATION_BODY_BYTES = 1024
const MAX_IDEMPOTENCY_KEY_LENGTH = 256
const IDEMPOTENCY_KEY_RE = /^[A-Za-z0-9._:-]+$/
const STEP_UP_PATH = "/v1/auth/step-up/session"
const AGENT_PATH_PREFIX = "/v1/operator/agents/"
const STEP_UP_ACTION_PREFIX = "operator.agent."

function isAgentMutationAction(value: string): value is AgentMutationAction {
  return (AGENT_MUTATION_ACTIONS as readonly string[]).includes(value)
}

function invalidRequest(message: string): never {
  throw createError({
    statusCode: 400,
    statusMessage: message,
    data: { error: { code: "INVALID_REQUEST", message } },
  })
}

function agentNotFound(): never {
  throw createError({
    statusCode: 404,
    statusMessage: "Agent not found",
    data: { error: { code: "NOT_FOUND", message: "Agent not found" } },
  })
}

function originRejected(): never {
  throw createError({
    statusCode: 403,
    statusMessage: "Request origin is not allowed",
    data: { error: { code: "ORIGIN_REJECTED", message: "Request origin is not allowed." } },
  })
}

function fixedTarget(event: H3Event, path: string): URL {
  const origin = configuredOrigin(event)
  const target = new URL(path, origin)
  if (target.origin !== origin.origin || !target.pathname.startsWith(path.split("?")[0] ?? path)) {
    throw new OperatorUpstreamError(503, "API_ORIGIN_INVALID", "Operator API origin is invalid")
  }
  return target
}

/** Access and CSRF cookies only; refresh and unrelated cookies never cross. */
function mutationCookieHeader(event: H3Event): string {
  const names = [accessCookieName(event), csrfCookieName()]
  return names
    .map((name) => {
      const value = getCookie(event, name)
      return value ? `${name}=${value}` : ""
    })
    .filter(Boolean)
    .join("; ")
}

function forwardedHeaders(
  event: H3Event,
  cookieHeader: string,
  csrfHeader: string,
): Headers {
  const headers = new Headers({ Accept: "application/json" })
  if (cookieHeader) headers.set("Cookie", cookieHeader)
  headers.set("X-CSRF-Token", csrfHeader)
  const origin = getHeader(event, "origin")
  if (origin) headers.set("Origin", origin)
  const referer = getHeader(event, "referer")
  if (referer) headers.set("Referer", referer)
  return headers
}

function assertHttps(target: URL): void {
  if (target.protocol !== "https:") {
    throw new OperatorUpstreamError(
      503,
      "API_ORIGIN_INSECURE",
      "Operator API credentials require an HTTPS origin",
    )
  }
}

function upstreamError(
  status: number,
  parsed: unknown,
  fallbackCode: string,
  fallbackMessage: string,
): OperatorUpstreamError {
  const apiError = ApiErrorSchema.safeParse(parsed)
  return new OperatorUpstreamError(
    status,
    apiError.success ? apiError.data.error.code : fallbackCode,
    apiError.success ? apiError.data.error.message : fallbackMessage,
    apiError.success ? (apiError.data.error.request_id ?? null) : null,
  )
}

async function readUpstreamJson(response: Response): Promise<unknown> {
  return response.json().catch(() => null)
}

function idempotencyKey(event: H3Event): string | undefined {
  const header = getHeader(event, "idempotency-key")
  if (header === undefined) return undefined
  const value = header.trim()
  if (!value) return undefined
  if (value.length > MAX_IDEMPOTENCY_KEY_LENGTH || !IDEMPOTENCY_KEY_RE.test(value)) {
    invalidRequest("Idempotency-Key is invalid.")
  }
  return value
}

async function readCode(event: H3Event): Promise<string> {
  const body = await readJsonBodyCapped(event, MAX_MUTATION_BODY_BYTES)
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    invalidRequest("A 6-digit authentication code is required.")
  }
  const record = body as Record<string, unknown>
  if (Object.keys(record).some((key) => key !== "code")) {
    invalidRequest("Unexpected request body field.")
  }
  const code = record.code
  if (typeof code !== "string" || !TOTP_CODE_RE.test(code)) {
    invalidRequest("A 6-digit authentication code is required.")
  }
  return code
}

async function issueStepUp(
  event: H3Event,
  target: URL,
  action: AgentMutationAction,
  code: string,
  cookieHeader: string,
  csrfHeader: string,
): Promise<string> {
  const headers = forwardedHeaders(event, cookieHeader, csrfHeader)
  headers.set("Content-Type", "application/json")

  let response: Response
  try {
    response = await fetch(target, {
      method: "POST",
      headers,
      body: JSON.stringify({ action: `${STEP_UP_ACTION_PREFIX}${action}`, code }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5_000),
    })
  } catch {
    throw new OperatorUpstreamError(
      503,
      "STEP_UP_UNAVAILABLE",
      "Step-up verification is unavailable",
    )
  }

  const parsed = await readUpstreamJson(response)
  if (!response.ok) {
    throw upstreamError(
      response.status,
      parsed,
      "API_REQUEST_FAILED",
      "Operator API request failed",
    )
  }

  const token =
    parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>).token
      : null
  if (typeof token !== "string" || token.length === 0) {
    throw new OperatorUpstreamError(
      502,
      "INVALID_UPSTREAM_PAYLOAD",
      "Operator API returned an invalid payload",
    )
  }
  return token
}

async function applyMutation(
  event: H3Event,
  target: URL,
  proof: string,
  idempotency: string | undefined,
  cookieHeader: string,
  csrfHeader: string,
): Promise<OperatorAgent> {
  const headers = forwardedHeaders(event, cookieHeader, csrfHeader)
  headers.set("X-IBEX-Step-Up", proof)
  if (idempotency) headers.set("Idempotency-Key", idempotency)

  let response: Response
  try {
    response = await fetch(target, {
      method: "POST",
      headers,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5_000),
    })
  } catch {
    // A timeout or connection loss after the request left the BFF is ambiguous:
    // the API may have committed the change. Report that distinctly so the
    // operator reloads the agent instead of retrying a possibly applied change.
    throw new OperatorUpstreamError(
      503,
      "MUTATION_OUTCOME_UNKNOWN",
      "The change may have been applied. Reload the agent to confirm its status before trying again.",
    )
  }

  const parsed = await readUpstreamJson(response)
  if (!response.ok) {
    throw upstreamError(
      response.status,
      parsed,
      "API_REQUEST_FAILED",
      "Operator API request failed",
    )
  }

  const agent = OperatorAgentSchema.safeParse(parsed)
  if (!agent.success) {
    throw new OperatorUpstreamError(
      502,
      "INVALID_UPSTREAM_PAYLOAD",
      "Operator API returned an invalid payload",
    )
  }
  return agent.data
}

/**
 * Validate the fixed target, guard the origin, read `{code}`, issue a step-up
 * proof, and apply the mutation. A step-up refusal throws before the mutation
 * call is made, and a 401 on either call is never retried or refreshed: a
 * mutation must not be replayed by a hidden side-effect retry.
 */
export async function mutateAgentLifecycle(
  event: H3Event,
  agentId: string | undefined,
  action: string,
): Promise<OperatorAgent> {
  if (!isAgentMutationAction(action)) invalidRequest("Unsupported agent action.")
  if (!agentId || !AGENT_ID_RE.test(agentId)) agentNotFound()

  const origin = getHeader(event, "origin")
  if (!origin || origin !== getRequestURL(event).origin) originRejected()

  const csrfHeader = getHeader(event, "x-csrf-token")?.trim() ?? ""
  if (!csrfHeader) invalidRequest("X-CSRF-Token header is required.")

  const idempotency = idempotencyKey(event)
  const code = await readCode(event)
  const cookieHeader = mutationCookieHeader(event)

  const stepUpTarget = fixedTarget(event, STEP_UP_PATH)
  const mutationTarget = fixedTarget(
    event,
    `${AGENT_PATH_PREFIX}${encodeURIComponent(agentId)}/${action}`,
  )
  if (cookieHeader || code) {
    assertHttps(stepUpTarget)
    assertHttps(mutationTarget)
  }

  const proof = await issueStepUp(
    event,
    stepUpTarget,
    action,
    code,
    cookieHeader,
    csrfHeader,
  )
  return applyMutation(
    event,
    mutationTarget,
    proof,
    idempotency,
    cookieHeader,
    csrfHeader,
  )
}
