import { describe, expect, it, vi } from "vitest"

import {
  AGENT_ACTION_META,
  AGENT_LIFECYCLE_NEXT,
  agentLifecycleActions,
  agentMutationSuccessMessage,
  canApplyAgentAction,
  describeAgentMutationError,
  isSessionNotVerified,
  isValidStepUpCode,
  newIdempotencyKey,
  nextAgentStatus,
} from "../app/lib/agent-mutation"

function bffError(status: number, code?: string, message?: string) {
  return {
    statusCode: status,
    status,
    data: { error: { ...(code ? { code } : {}), ...(message ? { message } : {}) } },
  }
}

describe("agent lifecycle transition matrix", () => {
  it("mirrors the API matrix for every status", () => {
    expect(AGENT_LIFECYCLE_NEXT).toEqual({
      pause: { active: "paused" },
      activate: { paused: "active", archived: "active", suspended: "active" },
      archive: { active: "archived", paused: "archived", suspended: "archived" },
    })
    expect(agentLifecycleActions("active")).toEqual(["pause", "archive"])
    expect(agentLifecycleActions("paused")).toEqual(["activate", "archive"])
    expect(agentLifecycleActions("suspended")).toEqual(["activate", "archive"])
    expect(agentLifecycleActions("archived")).toEqual(["activate"])
  })

  it("offers no action for a missing or unexpected status", () => {
    expect(agentLifecycleActions(null)).toEqual([])
    expect(agentLifecycleActions(undefined)).toEqual([])
    expect(agentLifecycleActions("unknown" as never)).toEqual([])
  })

  it("maps each valid action to its next status and rejects invalid pairs", () => {
    expect(nextAgentStatus("pause", "active")).toBe("paused")
    expect(nextAgentStatus("activate", "paused")).toBe("active")
    expect(nextAgentStatus("activate", "suspended")).toBe("active")
    expect(nextAgentStatus("activate", "archived")).toBe("active")
    expect(nextAgentStatus("archive", "active")).toBe("archived")
    expect(nextAgentStatus("archive", "paused")).toBe("archived")
    expect(nextAgentStatus("pause", "paused")).toBeNull()
    expect(nextAgentStatus("pause", "archived")).toBeNull()
    expect(canApplyAgentAction("archive", "archived")).toBe(false)
    expect(canApplyAgentAction("pause", "active")).toBe(true)
  })
})

describe("agent action metadata and copy", () => {
  it("names the step-up action ids the API registry accepts", () => {
    expect(AGENT_ACTION_META.activate.stepUpAction).toBe("operator.agent.activate")
    expect(AGENT_ACTION_META.pause.stepUpAction).toBe("operator.agent.pause")
    expect(AGENT_ACTION_META.archive.stepUpAction).toBe("operator.agent.archive")
  })

  it("marks only archive as destructive and confirmation-bearing", () => {
    expect(AGENT_ACTION_META.activate.destructive).toBe(false)
    expect(AGENT_ACTION_META.pause.destructive).toBe(false)
    expect(AGENT_ACTION_META.archive.destructive).toBe(true)
    expect(AGENT_ACTION_META.activate.requiresConfirmation).toBe(false)
    expect(AGENT_ACTION_META.pause.requiresConfirmation).toBe(false)
    expect(AGENT_ACTION_META.archive.requiresConfirmation).toBe(true)
  })

  it("says archive revokes agent-bound tokens and reactivation does not restore them", () => {
    const copy = AGENT_ACTION_META.archive.consequence
    expect(copy).toContain("archived")
    expect(copy).toContain("revoked")
    expect(copy).toContain("Reactivating")
    expect(copy).toContain("does not restore")
  })

  it("announces the status returned by the API", () => {
    expect(agentMutationSuccessMessage({ status: "paused" })).toBe("Agent status updated to paused.")
    expect(agentMutationSuccessMessage({ status: "archived" })).toBe(
      "Agent status updated to archived.",
    )
  })
})

describe("step-up code validation", () => {
  it("accepts exactly six ASCII digits", () => {
    expect(isValidStepUpCode("123456")).toBe(true)
    expect(isValidStepUpCode("000000")).toBe(true)
    for (const value of ["12345", "1234567", "12345a", " 123456", "123456 ", "", "１２３４５６"]) {
      expect(isValidStepUpCode(value), value).toBe(false)
    }
  })
})

describe("idempotency key generation", () => {
  it("returns a fresh UUID for each confirm attempt", () => {
    const first = newIdempotencyKey()
    const second = newIdempotencyKey()
    expect(first).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
    )
    expect(second).not.toBe(first)
  })

  it("uses crypto.randomUUID", () => {
    const spy = vi.spyOn(crypto, "randomUUID").mockReturnValue(
      "11111111-1111-4111-8111-111111111111",
    )
    expect(newIdempotencyKey()).toBe("11111111-1111-4111-8111-111111111111")
    expect(spy).toHaveBeenCalledTimes(1)
    spy.mockRestore()
  })
})

describe("agent mutation error mapping", () => {
  it("maps 401 to a sign-in message", () => {
    expect(describeAgentMutationError(bffError(401, "INVALID_SESSION", "Session required"))).toMatchObject({
      kind: "sign-in",
      code: "INVALID_SESSION",
    })
  })

  it("separates invalid code, step-up required, and role refusal on 403", () => {
    expect(
      describeAgentMutationError(
        bffError(403, "PERMISSION_ELEVATION_DENIED", "invalid step-up code"),
      ),
    ).toMatchObject({ kind: "invalid-code" })
    expect(
      describeAgentMutationError(
        bffError(403, "INSUFFICIENT_PERMISSIONS", "Step-up authentication required"),
      ),
    ).toMatchObject({ kind: "step-up-required" })
    expect(
      describeAgentMutationError(
        bffError(403, "INSUFFICIENT_PERMISSIONS", "requires ORG_SETTINGS_WRITE"),
      ),
    ).toMatchObject({ kind: "insufficient-role" })
  })

  it("maps CSRF and origin refusals to actionable non-role messages", () => {
    const csrfFailed = describeAgentMutationError(bffError(403, "csrf_failed", "missing or mismatched CSRF token"))
    const originFailed = describeAgentMutationError(bffError(403, "origin_failed", "origin is not allowed"))
    const bffOriginRejected = describeAgentMutationError(
      bffError(403, "ORIGIN_REJECTED", "Request origin is not allowed."),
    )
    const misconfigured = describeAgentMutationError(
      bffError(503, "csrf_misconfigured", "CSRF secret not configured"),
    )

    for (const view of [csrfFailed, originFailed, bffOriginRejected]) {
      expect(view.kind).toBe("error")
      expect(view.message).toContain("Reload the page")
      expect(view.message).not.toContain("owner or admin")
      expect(view.message).not.toContain("settings-write permission")
    }
    expect(csrfFailed.message).toBe(originFailed.message)
    expect(bffOriginRejected.message).toBe(originFailed.message)
    expect(misconfigured.kind).toBe("unavailable")
    expect(misconfigured.message).toContain("security configuration is unavailable")
    expect(misconfigured.message).not.toBe(csrfFailed.message)
    expect(misconfigured.code).toBe("csrf_misconfigured")
  })

  it("maps 404, 409, 429 and 503 to distinct outcomes", () => {
    expect(describeAgentMutationError(bffError(404, "NOT_FOUND"))).toMatchObject({
      kind: "not-found",
    })
    expect(describeAgentMutationError(bffError(409, "AGENT_STATUS_CONFLICT"))).toMatchObject({
      kind: "conflict",
      code: "AGENT_STATUS_CONFLICT",
      message: "The agent's status changed. Refresh the record and try again.",
    })
    expect(describeAgentMutationError(bffError(429, "RATE_LIMITED"))).toMatchObject({
      kind: "rate-limited",
    })
    expect(describeAgentMutationError(bffError(503, "SERVICE_DEGRADED"))).toMatchObject({
      kind: "unavailable",
    })
  })

  it("separates an in-progress idempotency key from a status conflict on 409", () => {
    const inProgress = describeAgentMutationError(bffError(409, "IDEMPOTENCY_IN_PROGRESS"))
    const statusConflict = describeAgentMutationError(bffError(409, "AGENT_STATUS_CONFLICT"))
    expect(inProgress).toMatchObject({
      kind: "in-progress",
      code: "IDEMPOTENCY_IN_PROGRESS",
    })
    expect(inProgress.message).toContain("still in progress")
    expect(inProgress.message).not.toBe(statusConflict.message)
    expect(describeAgentMutationError(bffError(409, "SOMETHING_ELSE"))).toMatchObject({
      kind: "conflict",
      message: "The agent's status changed. Refresh the record and try again.",
    })
  })

  it("maps an unknown mutation outcome distinctly from unavailable failures", () => {
    const unknown = describeAgentMutationError(bffError(503, "MUTATION_OUTCOME_UNKNOWN"))
    expect(unknown).toMatchObject({
      kind: "outcome-unknown",
      code: "MUTATION_OUTCOME_UNKNOWN",
    })
    expect(unknown.message).toContain("may have been applied")
    expect(unknown.message).toContain("Reload the agent")

    const stepUp = describeAgentMutationError(bffError(503, "STEP_UP_UNAVAILABLE"))
    expect(stepUp).toMatchObject({ kind: "unavailable", code: "STEP_UP_UNAVAILABLE" })
    expect(stepUp.message).toContain("Step-up verification")
    expect(stepUp.message).not.toBe(unknown.message)

    const unreachable = describeAgentMutationError(bffError(503, "OPERATOR_API_UNREACHABLE"))
    expect(unreachable).toMatchObject({ kind: "unavailable", code: "OPERATOR_API_UNREACHABLE" })
  })

  it("treats only 401/403 as a session-not-verified failure", () => {
    expect(isSessionNotVerified(bffError(401, "INVALID_SESSION"))).toBe(true)
    expect(isSessionNotVerified(bffError(403, "PERMISSION_DENIED"))).toBe(true)
    expect(isSessionNotVerified({ status: 401 })).toBe(true)
    expect(isSessionNotVerified({ response: { status: 403 } })).toBe(true)
    expect(isSessionNotVerified(bffError(500, "INTERNAL"))).toBe(false)
    expect(isSessionNotVerified(bffError(503, "SERVICE_DEGRADED"))).toBe(false)
    expect(isSessionNotVerified(new TypeError("fetch failed"))).toBe(false)
    expect(isSessionNotVerified(null)).toBe(false)
  })

  it("names audit unavailability when the upstream says audit", () => {
    const view = describeAgentMutationError(
      bffError(503, "SERVICE_DEGRADED", "audit record unavailable"),
    )
    expect(view.kind).toBe("unavailable")
    expect(view.message).toContain("audit log")
  })

  it("falls back to the upstream message or a generic failure", () => {
    expect(describeAgentMutationError(bffError(400, "VALIDATION_ERROR", "bad input"))).toMatchObject({
      kind: "error",
      message: "bad input",
    })
    expect(describeAgentMutationError(new Error("network"))).toMatchObject({
      kind: "error",
      message: "The agent could not be changed. Try again.",
    })
  })
})
