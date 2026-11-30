import { operatorAuthStatus, operatorErrorCode, operatorErrorMessage, operatorFailureDetail } from "@/lib/operator-error"
import { operatorRequestId } from "@/lib/session-read"

/** The two contracts the Evidence family reads live. */
export const EVIDENCE_SUMMARY_CONTRACT = "operator.evidence.summary.v1"
export const EVIDENCE_DELETIONS_CONTRACT = "operator.evidence.deletions.v1"

export { operatorRequestId }

/**
 * What an evidence read failed with, kept separate from the reader-facing
 * message so a page can tell a refusal (401/403) apart from an unavailable
 * dependency (503) without parsing prose.
 *
 * `useSurfaceData` reduces an error to its message, and the BFF serialises the
 * failure with the SSR payload, so the server and the hydrated browser classify
 * the same failure and render the same verdict.
 */
export type EvidenceReadFailure = {
  status: number | null
  code: string | null
  requestId: string | null
  /** The upstream's own message, for a log-shaped read. */
  message: string | null
  /** The reader-facing reason, keyed by error code (board 05's copy). */
  detail: string
}

type ErrorBody = {
  request_id?: unknown
  requestId?: unknown
  error?: { request_id?: unknown; requestId?: unknown }
}

function asString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null
}

function statusOf(error: unknown): number | null {
  const candidate = error as { statusCode?: unknown; status?: unknown } | null
  if (typeof candidate?.statusCode === "number") return candidate.statusCode
  if (typeof candidate?.status === "number") return candidate.status
  return null
}

/**
 * The request id the API echoes. `operatorRequestId` covers the snake_case
 * envelopes; the two camelCase fields below are the remaining shapes the shared
 * reader does not name.
 */
function requestIdOf(error: unknown): string | null {
  const direct = operatorRequestId(error)
  if (direct) return direct
  const body = (error as { data?: ErrorBody & { data?: ErrorBody } } | null)?.data
  return asString(body?.data?.error?.requestId) ?? asString(body?.data?.requestId)
}

export function describeEvidenceReadFailure(error: unknown): EvidenceReadFailure {
  return {
    status: operatorAuthStatus(error) ?? statusOf(error),
    code: operatorErrorCode(error),
    requestId: requestIdOf(error),
    message: operatorErrorMessage(error),
    detail: operatorFailureDetail(error),
  }
}

/** The mono line board 05 shows: contract · status · request id. */
export function evidenceFailureMeta(failure: EvidenceReadFailure | null, contract = EVIDENCE_SUMMARY_CONTRACT): string {
  if (!failure) return contract
  const parts = [contract]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
}

/** A 401 and a 403 are one classification with two different remedies. */
export function evidenceAuthStatus(failure: EvidenceReadFailure | null): 401 | 403 | null {
  return failure?.status === 401 || failure?.status === 403 ? failure.status : null
}
