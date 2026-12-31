import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import {
  LOGIN_COPY,
  LOGIN_PREVIEW_META,
  LOGIN_PREVIEW_STATES,
  LOGOUT_COPY,
  LOGOUT_PREVIEW_STATES,
  SESSION_ENDED_COPY,
  SESSION_EXPIRY_NOT_EXPOSED,
  abbreviateTarget,
  authVerdictView,
  failureFeedback,
  nextTargetLabel,
  parseLoginPreviewState,
  parseLogoutPreviewState,
  previewChrome,
  previewFeedback,
  previewNotice,
  roleChipLabel,
  sessionExpiresLabel,
} from "../app/lib/login-view"

const LOGIN_PAGE = readFileSync(
  path.resolve(import.meta.dirname, "../app/pages/login.vue"),
  "utf8",
)
const LOGOUT_PAGE = readFileSync(
  path.resolve(import.meta.dirname, "../app/pages/logout.vue"),
  "utf8",
)
const HEADER = readFileSync(
  path.resolve(import.meta.dirname, "../app/components/console/ConsoleHeader.vue"),
  "utf8",
)

/**
 * The pages that render a session refusal. They are read as source because the
 * defect was structural: every one of them carried its own 401/403 block.
 */
const REFUSAL_PAGES = [
  "../app/components/console/session/live/LiveSessionListView.vue",
  "../app/components/console/memory/live/LiveMemoryListView.vue",
  "../app/components/console/agent/detail/AgentSessionsView.vue",
  "../app/components/console/explore/ExploreView.vue",
  "../app/components/console/directive/list/DirectiveListView.vue",
  "../app/components/console/directive/detail/DirectiveDetailView.vue",
].map((relative) => ({
  file: relative,
  source: readFileSync(path.resolve(import.meta.dirname, relative), "utf8"),
}))

/** The shape `$fetch` sees from a Nitro `createError`, as the login page catches it. */
function bffError(status: number, message: string, code = "INVALID_TOKEN") {
  return {
    statusCode: status,
    status,
    data: { error: { code, message } },
  }
}

describe("login failure classification", () => {
  it("keeps the BFF's one message for 401 and 403", () => {
    expect(failureFeedback(bffError(401, LOGIN_COPY.rejected))).toMatchObject({
      kind: "invalid",
      message: LOGIN_COPY.rejected,
      tone: "crit",
      invalidField: true,
    })
    expect(failureFeedback(bffError(403, LOGIN_COPY.rejected))).toMatchObject({
      kind: "invalid",
      message: LOGIN_COPY.rejected,
    })
  })

  it("classifies a 403 ORIGIN_REJECTED as a distinct origin refusal, not a rejected token", () => {
    const feedback = failureFeedback(
      bffError(403, "Request origin is not allowed.", "ORIGIN_REJECTED"),
    )
    expect(feedback).toEqual({
      kind: "origin-rejected",
      message: LOGIN_COPY.originRejected,
      tone: "warn",
      icon: "alert",
      invalidField: false,
    })
    expect(feedback.message).not.toBe(LOGIN_COPY.rejected)
  })

  it("renders the rate-limit and unavailable messages verbatim", () => {
    expect(failureFeedback(bffError(429, LOGIN_COPY.rateLimited, "RATE_LIMITED")).message).toBe(
      LOGIN_COPY.rateLimited,
    )
    expect(
      failureFeedback(bffError(503, LOGIN_COPY.unavailable, "OPERATOR_API_UNREACHABLE")).kind,
    ).toBe("unavailable")
  })

  it("prefers the not-connected copy when the BFF reports an origin problem", () => {
    // The BFF's login mapper turns every 503 into the unavailable sentence, so
    // the code is the only honest way to tell a missing origin from a down API.
    const feedback = failureFeedback(
      bffError(503, LOGIN_COPY.unavailable, "API_ORIGIN_UNAVAILABLE"),
    )
    expect(feedback.kind).toBe("not-connected")
    expect(feedback.message).toBe(LOGIN_COPY.notConnected)
    expect(feedback.tone).toBe("warn")
  })

  it("treats a transport failure with no status as the API being unavailable", () => {
    expect(failureFeedback(new TypeError("fetch failed"))).toMatchObject({
      kind: "unavailable",
      message: LOGIN_COPY.unavailable,
    })
  })

  it("keeps a BFF validation message on a 400", () => {
    const feedback = failureFeedback(
      bffError(400, "A personal access token is required.", "INVALID_REQUEST"),
    )
    expect(feedback.kind).toBe("invalid")
    expect(feedback.message).toBe("A personal access token is required.")
  })
})

describe("dev-only state switch", () => {
  it("is unreachable when the caller is not a development build", () => {
    for (const state of LOGIN_PREVIEW_STATES) {
      expect(parseLoginPreviewState(state, false), state).toBeNull()
    }
    for (const state of LOGOUT_PREVIEW_STATES) {
      expect(parseLogoutPreviewState(state, false), state).toBeNull()
    }
  })

  it("accepts every documented state in development and rejects anything else", () => {
    for (const state of LOGIN_PREVIEW_STATES) {
      expect(parseLoginPreviewState(state, true), state).toBe(state)
    }
    expect(parseLoginPreviewState("signed-out", true)).toBeNull()
    expect(parseLoginPreviewState(["empty"], true)).toBeNull()
    expect(parseLoginPreviewState(undefined, true)).toBeNull()
  })

  it("is wired to the compile-time dev flag in both auth pages", () => {
    expect(LOGIN_PAGE).toContain("const dev = import.meta.dev")
    expect(LOGIN_PAGE).toContain("parseLoginPreviewState(route.query.state, dev)")
    expect(LOGOUT_PAGE).toContain("parseLogoutPreviewState(route.query.state, import.meta.dev)")
  })
})

describe("login preview presentation", () => {
  it("renders the board's exact copy for every state", () => {
    expect(previewFeedback("empty")?.message).toBe("Enter a personal access token.")
    expect(previewFeedback("invalid")?.message).toBe(
      "That personal access token was not accepted.",
    )
    expect(previewFeedback("forbidden")?.message).toBe(
      "That personal access token was not accepted.",
    )
    expect(previewNotice("expired")?.message).toBe("You are signed out.")
    expect(previewFeedback("rate-limited")?.message).toBe(
      "Too many sign-in attempts. Wait a moment and try again.",
    )
    expect(previewFeedback("unavailable")?.message).toBe(
      "The operator API is unavailable right now. Try again shortly.",
    )
    expect(previewFeedback("not-connected")?.message).toBe(
      "This console is not connected to an operator API in this environment. Set the API origin for this deployment and try again.",
    )
    expect(previewFeedback("submitting")).toBeNull()
  })

  it("does not claim a 403 the page cannot distinguish", () => {
    // The BFF answers 401 and 403 with one message, so a warn-toned 403 box
    // would claim a distinction the login route cannot make. Board 10 shows the
    // 403 distinction on an authenticated read, where the remedy really differs.
    expect(previewFeedback("forbidden")).toEqual(previewFeedback("invalid"))
    expect(previewFeedback("forbidden")?.tone).toBe("crit")
  })

  it("puts the signed-out sentence above the field, not in the error slot", () => {
    // Board 08: a neutral notice with a check mark, no error border, no alert.
    expect(previewFeedback("expired")).toBeNull()
    expect(previewNotice("expired")).toEqual({ message: "You are signed out.", icon: "check" })
    expect(previewNotice("empty")).toBeNull()
    expect(previewNotice("invalid")).toBeNull()
    expect(previewNotice("not-connected")).toBeNull()
  })

  it("gives every state a board label and note", () => {
    expect(LOGIN_PREVIEW_META.invalid).toEqual({
      label: "Token rejected",
      note: "401 or 403 · same message for both",
    })
    for (const state of LOGIN_PREVIEW_STATES) {
      expect(LOGIN_PREVIEW_META[state].label.length, state).toBeGreaterThan(0)
      expect(LOGIN_PREVIEW_META[state].note.length, state).toBeGreaterThan(0)
    }
  })

  it("masks a filled field without inventing a value", () => {
    expect(previewChrome("invalid")).toMatchObject({
      masked: true,
      disabled: true,
      submitLabel: "Sign in",
    })
    expect(previewChrome("submitting")).toMatchObject({
      masked: true,
      disabled: true,
      submitLabel: "Signing in…",
    })
    expect(previewChrome("empty")).toMatchObject({
      masked: false,
      disabled: false,
      submitLabel: "Sign in",
    })
    expect(previewChrome("expired")).toMatchObject({ masked: false, disabled: false })
  })

  it("dims only the in-flight field and disables submit only where the board does", () => {
    // Board 08: the rejected, rate-limited and unavailable states keep a fully
    // visible field and an enabled submit; only "Signing in" dims both, and
    // "Not connected" draws submit disabled because there is no origin to call.
    for (const state of ["invalid", "forbidden", "rate-limited", "unavailable"] as const) {
      expect(previewChrome(state), state).toMatchObject({
        dimmed: false,
        submitDisabled: false,
      })
    }
    expect(previewChrome("submitting")).toMatchObject({ dimmed: true, submitDisabled: true })
    expect(previewChrome("not-connected")).toMatchObject({
      dimmed: false,
      disabled: false,
      submitDisabled: true,
    })
    expect(previewChrome("empty").submitDisabled).toBe(false)
    expect(previewChrome("expired").submitDisabled).toBe(false)
  })

  it("renders the signed-out notice above the token field", () => {
    expect(LOGIN_PAGE).toContain('v-if="notice" class="ix-login-notice"')
    expect(LOGIN_PAGE.indexOf('v-if="notice"')).toBeLessThan(
      LOGIN_PAGE.indexOf('id="operator-pat"'),
    )
    // Nothing dims the field or disables submit for the notice state.
    expect(LOGIN_PAGE).toContain("data-dimmed")
    expect(LOGIN_PAGE).not.toContain("data-disabled=")
  })

  it("draws the board's 26-dot mask, not a stored value", () => {
    const mask = /class="ix-login-mask" aria-hidden="true">\s*([•]+)/.exec(LOGIN_PAGE)
    expect(mask?.[1]).toHaveLength(26)
  })

  it("renders every state on the one card, so a state needs no second screen", () => {
    // Board 08 draws eight states of the same card, not a gallery page. The
    // dev-only switch stays; the gallery that mirrored it on the login route is
    // gone, so there is no second screen to reach a state through.
    expect(LOGIN_PAGE).not.toContain('route.query.state === "console"')
    expect(LOGIN_PAGE).not.toContain("auth-gallery-title")
    // The exit affordance is still development-only: it is inside the block the
    // page renders only when the dev-only switch resolved a state.
    const template = LOGIN_PAGE.slice(LOGIN_PAGE.indexOf("<template>"))
    expect(template.indexOf('v-if="chrome"')).toBeLessThan(template.indexOf("Exit preview"))
    expect(LOGIN_PAGE).toContain('<NuxtLink to="/login"')
    for (const state of LOGIN_PREVIEW_STATES) {
      expect(previewChrome(state).meta.label.length, state).toBeGreaterThan(0)
    }
  })

  it("uses the shell's letter mark rather than an image asset", () => {
    expect(LOGIN_PAGE).toContain("ix-login-mark-letter")
    expect(LOGIN_PAGE).not.toContain("<img")
  })

  it("does not store, pre-fill, or URL-carry a token", () => {
    expect(LOGIN_PAGE).not.toContain("localStorage")
    expect(LOGIN_PAGE).not.toContain("sessionStorage")
    expect(LOGIN_PAGE).toContain('body: { pat: token }')
    // The decorative mask is an aria-hidden span, never an input value.
    expect(LOGIN_PAGE).toContain('class="ix-login-mask" aria-hidden="true"')
    expect(LOGIN_PAGE).not.toContain('type="text"')
  })
})

describe("return target display", () => {
  it("matches the board's one-line abbreviation", () => {
    expect(abbreviateTarget("/sessions/7c3f9e21-aaaa-bbbb-cccc-dddddddddddd")).toBe(
      "/sessions/7c3f9e21…",
    )
    expect(abbreviateTarget("/memories/8e2c4a1f")).toBe("/memories/8e2c4a1f")
    expect(nextTargetLabel("/")).toBeNull()
    expect(nextTargetLabel("/explore?limit=10")).toBe("/explore?limit=10")
  })
})

describe("in-console auth presentation (board 10)", () => {
  it("renders the board's 401 copy and its remedy", () => {
    expect(
      authVerdictView({
        status: 401,
        resource: "sessions",
        contract: "operator.sessions.read.v1",
      }),
    ).toEqual({
      status: 401,
      title: "Sign in to read sessions",
      body: "There is no signed-in session. Nothing is shown because the console never keeps old data after a sign-out.",
      source: "operator.sessions.read.v1 · 401",
      tone: "warn",
      action: "sign-in",
    })
  })

  it("renders the board's 403 copy and refuses the sign-in remedy", () => {
    expect(
      authVerdictView({
        status: 403,
        resource: "evidence",
        contract: "operator.evidence.summary.v1",
      }),
    ).toEqual({
      status: 403,
      title: "Your session cannot read this",
      body: "You are signed in, but this token lacks the grant for evidence reads. Signing in again with the same token will not change that. Ask an organization admin for a token with this permission.",
      source: "operator.evidence.summary.v1 · 403",
      tone: "crit",
      action: "another-token",
    })
  })

  it("keeps a page's own sentence when that page's copy is frozen", () => {
    const view = authVerdictView({
      status: 401,
      resource: "sessions",
      contract: "operator.sessions.read.v1",
      title: "An operator session is required to read sessions",
      body: "Sign in with a session that can read this organization. No fixture rows are substituted.",
    })
    expect(view.title).toBe("An operator session is required to read sessions")
    expect(view.body).toBe(
      "Sign in with a session that can read this organization. No fixture rows are substituted.",
    )
    // The overridden sentence does not change the remedy or the source line.
    expect(view.tone).toBe("warn")
    expect(view.action).toBe("sign-in")
    expect(view.source).toBe("operator.sessions.read.v1 · 401")
  })

  it("words the overridden 403 remedy the same way", () => {
    const view = authVerdictView({
      status: 403,
      resource: "directives",
      contract: "operator.directives.get.v1",
      body: "The signed-in session lacks the operator.directives.get.v1 grant.",
    })
    expect(view.title).toBe("Your session cannot read this")
    expect(view.body).toBe("The signed-in session lacks the operator.directives.get.v1 grant.")
    expect(view.action).toBe("another-token")
    expect(view.source).toBe("operator.directives.get.v1 · 403")
  })

  it("treats a blank override as no override", () => {
    const view = authVerdictView({
      status: 401,
      resource: "sessions",
      contract: "operator.sessions.read.v1",
      title: "  ",
      body: "",
    })
    expect(view.title).toBe("Sign in to read sessions")
    expect(view.body).toContain("There is no signed-in session.")
  })

  it("has every refusal page render the shared block, not its own", () => {
    for (const page of REFUSAL_PAGES) {
      expect(page.source, page.file).toContain("<AuthVerdict")
      expect(page.source, page.file).toContain(':status="authStatus"')
      // The hand-rolled shape this defect was reported for: one verdict per
      // status, each with its own title/body and sign-in flag.
      expect(page.source, page.file).not.toContain('v-if="authStatus === 401"')
      expect(page.source, page.file).not.toContain('v-else-if="authStatus === 401"')
      expect(page.source, page.file).not.toContain('v-else-if="authStatus === 403"')
    }
  })

  it("qualifies the role chip as agent-lifecycle-only and never invents a role", () => {
    expect(roleChipLabel("owner")).toBe("owner · agent lifecycle only")
    expect(roleChipLabel(null)).toBe("session · agent lifecycle only")
    expect(roleChipLabel("  ")).toBe("session · agent lifecycle only")
  })

  it("uses the board's session-ended copy and expiry line", () => {
    expect(SESSION_ENDED_COPY.title).toBe("Session ended")
    expect(sessionExpiresLabel(14)).toBe("Session expires in 14 min, renews on activity")
    expect(SESSION_EXPIRY_NOT_EXPOSED.source).toBe("operator.context.v1")
  })

  it("labels the shell's role chip through the shared component", () => {
    // The header renders the shared chip, so the wording cannot drift into a
    // second copy of the write-boundary suffix.
    expect(HEADER).toContain("<AuthRoleChip")
    expect(HEADER).not.toContain("· read-only")
    expect(HEADER).not.toContain("· agent lifecycle only")
    expect(HEADER).not.toContain("Session expires in")
  })

  it("words the sign-out confirmation from the board", () => {
    expect(LOGOUT_COPY.signingOut).toBe("Signing out…")
    expect(LOGOUT_COPY.signedOut).toBe("You are signed out.")
    expect(LOGOUT_COPY.body).toContain("If the API cannot be reached")
  })
})
