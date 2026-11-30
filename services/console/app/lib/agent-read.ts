import { describeSessionReadFailure, operatorRequestId, type SessionReadFailure } from "@/lib/session-read"

/**
 * What an agent read failed with.
 *
 * The BFF classifies an operator failure identically for every read — status,
 * stable code, request id, reader-facing message — so the classification lives in
 * one place (`session-read`, where it landed first) and this module only gives it
 * the Agents contract name. A second copy of the rule is how a 401 becomes a 403
 * on one page and not another.
 */
export const AGENTS_CONTRACT = "operator.agents.read.v1"

export type AgentReadFailure = SessionReadFailure

export const describeAgentReadFailure = describeSessionReadFailure

export { operatorRequestId }

/** The mono line board 05 shows: contract · status · request id. */
export function agentFailureMeta(failure: AgentReadFailure | null): string {
  if (!failure) return AGENTS_CONTRACT
  const parts = [AGENTS_CONTRACT]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
}
