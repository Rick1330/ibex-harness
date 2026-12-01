import { operatorAuthStatus, operatorErrorCode, operatorErrorMessage } from "@/lib/operator-error"

/** The contract the memory reads are served under. */
export const MEMORIES_CONTRACT = "operator.memories.read.v1"

/**
 * What a memory read failed with, kept separate from the reader-facing message
 * so the page can tell a refusal (401/403) apart from an unavailable dependency
 * (503) without parsing prose.
 *
 * `useSurfaceData` reduces an error to its message, so the page records this
 * shape in page state — it is serialised with the SSR payload, so the server and
 * the hydrated browser classify the same failure and render the same verdict.
 */
export type MemoryReadFailure = {
  status: number | null
  code: string | null
  requestId: string | null
  message: string | null
}

type ErrorBody = {
  request_id?: unknown
  requestId?: unknown
  error?: { request_id?: unknown; requestId?: unknown }
}

function asString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null
}

/** The request id the API echoes, in either envelope shape the BFF can return. */
export function operatorRequestId(error: unknown): string | null {
  const candidate = error as { data?: ErrorBody & { data?: ErrorBody } } | null
  const body = candidate?.data
  return (
    asString(body?.error?.request_id) ??
    asString(body?.error?.requestId) ??
    asString(body?.request_id) ??
    asString(body?.requestId) ??
    asString(body?.data?.error?.request_id) ??
    asString(body?.data?.request_id) ??
    null
  )
}

function statusOf(error: unknown): number | null {
  const candidate = error as { statusCode?: unknown; status?: unknown } | null
  if (typeof candidate?.statusCode === "number") return candidate.statusCode
  if (typeof candidate?.status === "number") return candidate.status
  return null
}

export function describeMemoryReadFailure(error: unknown): MemoryReadFailure {
  return {
    status: operatorAuthStatus(error) ?? statusOf(error),
    code: operatorErrorCode(error),
    requestId: operatorRequestId(error),
    message: operatorErrorMessage(error),
  }
}

/** The mono line board 05 shows: contract · status · request id. */
export function memoryFailureMeta(failure: MemoryReadFailure | null): string {
  if (!failure) return MEMORIES_CONTRACT
  const parts = [MEMORIES_CONTRACT]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
}
