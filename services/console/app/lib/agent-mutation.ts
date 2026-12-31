import { operatorErrorCode, operatorErrorMessage } from "@/lib/operator-error"
import type { AgentStatus, OperatorAgent } from "~~/shared/operator/contracts"

/**
 * Client-side model for the agent lifecycle mutations (P0-05).
 *
 * The transition matrix mirrors the API's `_LIFECYCLE_NEXT` exactly: the UI
 * only offers actions the API will accept from the current status, and an
 * unexpected status offers none. The UI never changes status optimistically;
 * it applies the `OperatorAgent` the API returns.
 */

export const AGENT_MUTATION_ACTIONS = ["activate", "pause", "archive"] as const
export type AgentMutationAction = (typeof AGENT_MUTATION_ACTIONS)[number]

export type AgentStepUpAction =
  | "operator.agent.activate"
  | "operator.agent.pause"
  | "operator.agent.archive"

export type AgentMutationMeta = {
  action: AgentMutationAction
  label: string
  confirmLabel: string
  stepUpAction: AgentStepUpAction
  consequence: string
  requiresConfirmation: boolean
  destructive: boolean
}

export const AGENT_LIFECYCLE_NEXT: Record<
  AgentMutationAction,
  Partial<Record<AgentStatus, AgentStatus>>
> = {
  pause: { active: "paused" },
  activate: { paused: "active", archived: "active", suspended: "active" },
  archive: { active: "archived", paused: "archived", suspended: "archived" },
}

export const AGENT_ACTION_ORDER: readonly AgentMutationAction[] = [
  "activate",
  "pause",
  "archive",
]

export const AGENT_ACTION_META: Record<AgentMutationAction, AgentMutationMeta> = {
  activate: {
    action: "activate",
    label: "Activate",
    confirmLabel: "Activate agent",
    stepUpAction: "operator.agent.activate",
    consequence: "The agent becomes active and resumes serving requests.",
    requiresConfirmation: false,
    destructive: false,
  },
  pause: {
    action: "pause",
    label: "Pause",
    confirmLabel: "Pause agent",
    stepUpAction: "operator.agent.pause",
    consequence: "The agent becomes paused and stops serving new requests until it is activated.",
    requiresConfirmation: false,
    destructive: false,
  },
  archive: {
    action: "archive",
    label: "Archive",
    confirmLabel: "Archive agent",
    stepUpAction: "operator.agent.archive",
    consequence:
      "The agent's status becomes archived and agent-bound tokens are revoked. Reactivating the agent does not restore revoked tokens.",
    requiresConfirmation: true,
    destructive: true,
  },
}

/** Actions the API accepts from `status`, in stable display order. */
export function agentLifecycleActions(status: AgentStatus | null | undefined): AgentMutationAction[] {
  if (!status) return []
  return AGENT_ACTION_ORDER.filter((action) => status in AGENT_LIFECYCLE_NEXT[action])
}

export function nextAgentStatus(
  action: AgentMutationAction,
  status: AgentStatus,
): AgentStatus | null {
  return AGENT_LIFECYCLE_NEXT[action][status] ?? null
}

export function canApplyAgentAction(
  action: AgentMutationAction,
  status: AgentStatus | null | undefined,
): boolean {
  return Boolean(status) && nextAgentStatus(action, status as AgentStatus) !== null
}

/** The status the UI announces after applying the API's response. */
export function agentMutationSuccessMessage(agent: Pick<OperatorAgent, "status">): string {
  return `Agent status updated to ${agent.status}.`
}

const TOTP_CODE_RE = /^[0-9]{6}$/

/** A step-up code is exactly six ASCII digits. */
export function isValidStepUpCode(value: string): boolean {
  return TOTP_CODE_RE.test(value)
}

/**
 * A fresh idempotency key for one confirm attempt. The component keeps the
 * value for retries of the same attempt so a replay cannot apply twice.
 */
export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}

export type AgentMutationErrorKind =
  | "sign-in"
  | "insufficient-role"
  | "invalid-code"
  | "step-up-required"
  | "not-found"
  | "conflict"
  | "in-progress"
  | "rate-limited"
  | "unavailable"
  | "outcome-unknown"
  | "error"

export type AgentMutationErrorView = {
  kind: AgentMutationErrorKind
  message: string
  code: string | null
}

function statusOf(error: unknown): number | null {
  const candidate = error as {
    statusCode?: unknown
    status?: unknown
    response?: { status?: unknown }
  } | null
  if (typeof candidate?.statusCode === "number") return candidate.statusCode
  if (typeof candidate?.status === "number") return candidate.status
  if (typeof candidate?.response?.status === "number") return candidate.response.status
  return null
}

/**
 * Whether an error means the caller's session could not be verified (401/403).
 * A network failure, timeout, or 5xx has no status (or a non-auth status) and
 * must not be treated as a session problem.
 */
export function isSessionNotVerified(error: unknown): boolean {
  const status = statusOf(error)
  return status === 401 || status === 403
}

/**
 * Map a failed mutation response to a reader-facing message.
 *
 * Uses the shared `operatorErrorCode`/`operatorErrorMessage` readers so the
 * stable envelope is read the same way as every other Console surface. The
 * 403 split is deliberate: an invalid code can be retried in the dialog, a
 * step-up refusal asks for a fresh code, and a role/permission refusal needs an
 * owner or admin with ORG_SETTINGS_WRITE.
 */
export function describeAgentMutationError(error: unknown): AgentMutationErrorView {
  const status = statusOf(error)
  const code = operatorErrorCode(error)
  const upstreamMessage = operatorErrorMessage(error)

  if (status === 401) {
    return {
      kind: "sign-in",
      message: "Your session has ended. Sign in again to change this agent.",
      code,
    }
  }

  if (status === 403) {
    if (code === "csrf_failed" || code === "origin_failed" || code === "ORIGIN_REJECTED") {
      return {
        kind: "error",
        message:
          "Your session's security token is stale or the request origin was rejected. Reload the page and try again.",
        code,
      }
    }
    if (code === "PERMISSION_ELEVATION_DENIED") {
      return {
        kind: "invalid-code",
        message: "That authentication code was not accepted. Try again.",
        code,
      }
    }
    const stepUp = `step-up authentication required`
    if (upstreamMessage?.toLowerCase().includes("step-up") || upstreamMessage?.toLowerCase() === stepUp) {
      return {
        kind: "step-up-required",
        message: "Additional verification is required. Enter a new 6-digit authentication code.",
        code,
      }
    }
    return {
      kind: "insufficient-role",
      message:
        "This action requires an organization owner or admin with the settings-write permission.",
      code,
    }
  }

  if (status === 404) {
    return { kind: "not-found", message: "This agent was not found in the current organization.", code }
  }

  if (status === 409) {
    if (code === "IDEMPOTENCY_IN_PROGRESS") {
      return {
        kind: "in-progress",
        message: "An earlier change to this agent is still in progress. Wait a moment and try again.",
        code,
      }
    }
    return {
      kind: "conflict",
      message: "The agent's status changed. Refresh the record and try again.",
      code,
    }
  }

  if (status === 429) {
    return {
      kind: "rate-limited",
      message: "Too many authentication attempts. Wait a moment and try again.",
      code,
    }
  }

  if (status === 503) {
    if (code === "csrf_misconfigured") {
      return {
        kind: "unavailable",
        message: "Console mutation security configuration is unavailable. Try again later.",
        code,
      }
    }
    if (code === "MUTATION_OUTCOME_UNKNOWN") {
      return {
        kind: "outcome-unknown",
        message: "The change may have been applied. Reload the agent to confirm its status before trying again.",
        code,
      }
    }
    if (code === "STEP_UP_UNAVAILABLE") {
      return {
        kind: "unavailable",
        message: "Step-up verification is unavailable. Try again shortly.",
        code,
      }
    }
    const auditUnavailable = `${code ?? ""} ${upstreamMessage ?? ""}`.toLowerCase().includes("audit")
    return {
      kind: "unavailable",
      message: auditUnavailable
        ? "The change could not be recorded in the audit log, so it was not applied. Try again shortly."
        : "The operator API is unavailable right now. Try again shortly.",
      code,
    }
  }

  return {
    kind: "error",
    message: upstreamMessage ?? "The agent could not be changed. Try again.",
    code,
  }
}
