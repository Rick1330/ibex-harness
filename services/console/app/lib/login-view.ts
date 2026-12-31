/**
 * Pure login presentation: the board-08 copy, the BFF failure classification,
 * the dev-only state switch and the return-target abbreviation.
 *
 * The page renders from this module and the tests exercise it without a DOM.
 * Nothing here authenticates: a preview state can change what is shown, never
 * what is sent. The token still travels only in the login request body, and the
 * preview switch is rejected outright when `dev` is false.
 */
import { operatorErrorCode, operatorErrorMessage } from "./operator-error"

/* -------------------------------------------------------------------------- */
/* Exact copy (board 07/08)                                                    */
/* -------------------------------------------------------------------------- */

export const LOGIN_COPY = {
  empty: "Enter a personal access token.",
  rejected: "That personal access token was not accepted.",
  originRejected: "Sign-in was rejected because the request came from another site. Open the console at its own address and try again.",
  rateLimited: "Too many sign-in attempts. Wait a moment and try again.",
  unavailable: "The operator API is unavailable right now. Try again shortly.",
  notConnected:
    "This console is not connected to an operator API in this environment. Set the API origin for this deployment and try again.",
  signedOut: "You are signed out.",
  unknown: "Sign-in failed. Try again.",
} as const

export const LOGIN_HELP =
  "The token is exchanged once for an HttpOnly session cookie. It is never stored in this browser."

export const LOGIN_FOOTER_LEFT = "IBEX HARNESS · LOCAL · PROVISIONAL CONSOLE"
export const LOGIN_FOOTER_RIGHT = "sessions use HttpOnly cookies · no token reaches browser storage"

/* -------------------------------------------------------------------------- */
/* Failure classification                                                      */
/* -------------------------------------------------------------------------- */

export type LoginFailureKind =
  | "empty"
  | "invalid"
  | "forbidden"
  | "origin-rejected"
  | "expired"
  | "rate-limited"
  | "unavailable"
  | "not-connected"
  | "unknown"

export type LoginIcon = "none" | "alert" | "check"

export type LoginFeedback = {
  kind: LoginFailureKind
  message: string
  /** `crit` is a refusal, `warn` is a deployment condition. */
  tone: "crit" | "warn"
  icon: LoginIcon
  /** A refusal that can be corrected; a deployment condition is not a field error. */
  invalidField: boolean
}

function statusOf(error: unknown): number | null {
  const candidate = error as
    | { statusCode?: unknown; status?: unknown; response?: { status?: unknown } }
    | null
  for (const value of [candidate?.statusCode, candidate?.status, candidate?.response?.status]) {
    if (typeof value === "number") return value
  }
  return null
}

/**
 * The BFF maps 401 and 403 token refusals to one message (`loginErrorMessage`),
 * so a token 403 keeps the invalid-token sentence. The one exception is the
 * login route's own origin check, which rejects a cross-origin POST with
 * `ORIGIN_REJECTED` before the token is read; that is a different condition
 * and gets its own copy rather than blaming the token.
 */
export function failureFeedback(error: unknown): LoginFeedback {
  const status = statusOf(error)
  const code = operatorErrorCode(error)
  const message = operatorErrorMessage(error)

  if (code?.startsWith("API_ORIGIN_")) {
    return {
      kind: "not-connected",
      message: LOGIN_COPY.notConnected,
      tone: "warn",
      icon: "alert",
      invalidField: false,
    }
  }
  if (code === "ORIGIN_REJECTED") {
    return {
      kind: "origin-rejected",
      message: LOGIN_COPY.originRejected,
      tone: "warn",
      icon: "alert",
      invalidField: false,
    }
  }
  if (status === 429) {
    return {
      kind: "rate-limited",
      message: message ?? LOGIN_COPY.rateLimited,
      tone: "crit",
      icon: "none",
      invalidField: true,
    }
  }
  if (status === 400 || status === 401 || status === 403) {
    return {
      kind: "invalid",
      message: message ?? LOGIN_COPY.rejected,
      tone: "crit",
      icon: "none",
      invalidField: true,
    }
  }
  if (status === null || status === 502 || status === 503 || status === 504) {
    return {
      kind: "unavailable",
      message: message ?? LOGIN_COPY.unavailable,
      tone: "crit",
      icon: "none",
      invalidField: true,
    }
  }
  return {
    kind: "unknown",
    message: message ?? LOGIN_COPY.unknown,
    tone: "crit",
    icon: "none",
    invalidField: true,
  }
}

/* -------------------------------------------------------------------------- */
/* Dev-only state switch (board 08)                                            */
/* -------------------------------------------------------------------------- */

export const LOGIN_PREVIEW_STATES = [
  "empty",
  "invalid",
  "forbidden",
  "expired",
  "rate-limited",
  "unavailable",
  "not-connected",
  "submitting",
] as const

export type LoginPreviewState = (typeof LOGIN_PREVIEW_STATES)[number]

export type LoginPreviewMeta = {
  /** The board's own label for the state. */
  label: string
  /** The board's own one-line note for the state. */
  note: string
}

export const LOGIN_PREVIEW_META: Record<LoginPreviewState, LoginPreviewMeta> = {
  empty: { label: "Empty submit", note: "client check, nothing sent" },
  invalid: { label: "Token rejected", note: "401 or 403 · same message for both" },
  forbidden: {
    label: "Forbidden",
    note: "403 · same message and same box as an invalid token",
  },
  expired: { label: "Session ended", note: "after sign out or revoked session family" },
  "rate-limited": { label: "Rate limited", note: "429" },
  unavailable: { label: "API unavailable", note: "503 · fails closed, nothing cached" },
  "not-connected": { label: "Not connected", note: "API origin missing or not HTTPS" },
  submitting: { label: "Signing in", note: "field disabled, token cleared on success" },
}

/**
 * Reads `?state=` only when the caller says this is a development build.
 *
 * The login page is the security boundary, so the guard is a required argument
 * rather than a default: a caller cannot forget it and accidentally ship the
 * preview switch, and the tests can exercise both branches.
 */
export function parseLoginPreviewState(
  value: unknown,
  dev: boolean,
): LoginPreviewState | null {
  if (!dev || typeof value !== "string") return null
  return (LOGIN_PREVIEW_STATES as readonly string[]).includes(value)
    ? (value as LoginPreviewState)
    : null
}

export type LoginPreviewChrome = {
  meta: LoginPreviewMeta
  /** Draws the board's dot row. Decorative; the input itself stays empty. */
  masked: boolean
  /** The input is not editable (a masked field must not be typed into blindly). */
  disabled: boolean
  /** The board dims the field to 60% — only while the request is in flight. */
  dimmed: boolean
  /** The board draws the submit control disabled for these states. */
  submitDisabled: boolean
  submitLabel: string
}

const MASKED_STATES: ReadonlySet<LoginPreviewState> = new Set([
  "invalid",
  "forbidden",
  "rate-limited",
  "unavailable",
  "submitting",
])

/** Board 08 dims the field only for the in-flight state. */
const DIMMED_STATES: ReadonlySet<LoginPreviewState> = new Set(["submitting"])

/**
 * Board 08 draws the submit control disabled where the form cannot succeed:
 * a request already in flight, or a deployment with no API origin to reach.
 * The live page keeps its own rule (`submitting` only): if a real origin problem
 * is fixed while the page is open, the operator can retry without a reload.
 */
const SUBMIT_DISABLED_STATES: ReadonlySet<LoginPreviewState> = new Set([
  "submitting",
  "not-connected",
])

/**
 * What a preview state changes in the form chrome.
 *
 * `masked` draws the board's dot row inside the field. It is a decorative
 * overlay, never an input value: no token is invented, and the real input stays
 * empty. Masked fields are disabled so a reviewer cannot type into an invisible
 * control; only the in-flight state is also dimmed.
 */
export function previewChrome(state: LoginPreviewState): LoginPreviewChrome {
  const meta = LOGIN_PREVIEW_META[state]
  return {
    meta,
    masked: MASKED_STATES.has(state),
    disabled: MASKED_STATES.has(state),
    dimmed: DIMMED_STATES.has(state),
    submitDisabled: SUBMIT_DISABLED_STATES.has(state),
    submitLabel: state === "submitting" ? "Signing in…" : "Sign in",
  }
}

/* -------------------------------------------------------------------------- */
/* Notice placement (board 08: "Session ended" sits above the field)           */
/* -------------------------------------------------------------------------- */

export type LoginNotice = {
  message: string
  /** Only the board's check mark; a wrong token is never marked with an icon. */
  icon: "check"
}

/**
 * The board renders two states as a neutral notice *above* the token field
 * rather than as a field error below it:
 *
 * - `expired` — "You are signed out." with a check mark. Nothing is wrong with
 *   the field, so an error border would be a lie.
 * - the return target — rendered by the page from `nextTargetLabel`, because it
 *   is the only notice whose text depends on the sanitised `next` value.
 */
export function previewNotice(state: LoginPreviewState): LoginNotice | null {
  if (state !== "expired") return null
  return { message: LOGIN_COPY.signedOut, icon: "check" }
}

/**
 * The below-field sentence for a preview state.
 *
 * `submitting` has no sentence; `expired` renders as a notice above the field
 * (`previewNotice`). `forbidden` is deliberately identical to `invalid`: the BFF
 * answers 401 and 403 with one message, so a different treatment on this page
 * would claim a distinction the page cannot make. Board 10 shows the 403
 * distinction where it is real — a read that is already authenticated.
 */
export function previewFeedback(state: LoginPreviewState): LoginFeedback | null {
  switch (state) {
    case "empty":
      return {
        kind: "empty",
        message: LOGIN_COPY.empty,
        tone: "crit",
        icon: "none",
        invalidField: true,
      }
    case "invalid":
    case "forbidden":
      return {
        kind: "invalid",
        message: LOGIN_COPY.rejected,
        tone: "crit",
        icon: "none",
        invalidField: true,
      }
    case "expired":
      return null
    case "rate-limited":
      return {
        kind: "rate-limited",
        message: LOGIN_COPY.rateLimited,
        tone: "crit",
        icon: "none",
        invalidField: true,
      }
    case "unavailable":
      return {
        kind: "unavailable",
        message: LOGIN_COPY.unavailable,
        tone: "crit",
        icon: "none",
        invalidField: true,
      }
    case "not-connected":
      return {
        kind: "not-connected",
        message: LOGIN_COPY.notConnected,
        tone: "warn",
        icon: "alert",
        invalidField: false,
      }
    case "submitting":
      return null
  }
}

/* -------------------------------------------------------------------------- */
/* Return target (board 08 "Redirected from a page")                           */
/* -------------------------------------------------------------------------- */

/**
 * Abbreviate a sanitised return target for display. The full target is still
 * what the router replaces to; only the sentence is shortened, because the
 * board shows one line and a long query would push the form down.
 */
export function abbreviateTarget(target: string, max = 18): string {
  if (target.length <= max) return target
  return `${target.slice(0, max)}…`
}

/** The return-target sentence, or null when the login page is the destination. */
export function nextTargetLabel(target: string): string | null {
  if (target === "/") return null
  return abbreviateTarget(target)
}

/* -------------------------------------------------------------------------- */
/* Sign-out confirmation (board 09/10) and its dev-only preview                */
/* -------------------------------------------------------------------------- */

export const LOGOUT_COPY = {
  signingOut: "Signing out…",
  body: "Revoking your session and clearing cookies. If the API cannot be reached, cookies in this browser are cleared anyway.",
  signedOut: "You are signed out.",
  returnToSignIn: "Return to sign in",
} as const

export const LOGOUT_PREVIEW_STATES = ["signing-out", "signed-out"] as const

export type LogoutPreviewState = (typeof LOGOUT_PREVIEW_STATES)[number]

export const LOGOUT_PREVIEW_META: Record<LogoutPreviewState, LoginPreviewMeta> = {
  "signing-out": { label: "Signing out", note: "/logout · revocation in progress" },
  "signed-out": { label: "Session ended", note: "after sign out or revoked session family" },
}

/**
 * The sign-out preview vocabulary. The page still runs the real revocation and
 * only suppresses the redirect, so a preview can never leave a live session
 * behind while showing a signed-out screen. Production rejects the parameter.
 */
export function parseLogoutPreviewState(
  value: unknown,
  dev: boolean,
): LogoutPreviewState | null {
  if (!dev || typeof value !== "string") return null
  return (LOGOUT_PREVIEW_STATES as readonly string[]).includes(value)
    ? (value as LogoutPreviewState)
    : null
}

/* -------------------------------------------------------------------------- */
/* In-console auth components (board 10), same module so tests see one copy    */
/* -------------------------------------------------------------------------- */

export type AuthVerdictStatus = 401 | 403

export type AuthVerdictView = {
  status: AuthVerdictStatus
  title: string
  body: string
  source: string
  tone: "warn" | "crit"
  action: "sign-in" | "another-token"
}

export function authVerdictView(input: {
  status: AuthVerdictStatus
  /** What the read is for: "sessions" gives the board's exact sentence. */
  resource: string
  /** The contract path the refusal came from, e.g. `operator.sessions.read.v1`. */
  contract: string
  /**
   * The board's copy, or the page's when the page's sentence is already frozen.
   * A page that overrides a sentence still renders the shared verdict: the icon,
   * the tone, the contract line and the 401/403 remedy stay in one place.
   */
  title?: string
  body?: string
}): AuthVerdictView {
  const { status, resource, contract } = input
  const title = input.title?.trim() || null
  const body = input.body?.trim() || null
  if (status === 401) {
    return {
      status,
      title: title ?? `Sign in to read ${resource}`,
      body:
        body ??
        "There is no signed-in session. Nothing is shown because the console never keeps old data after a sign-out.",
      source: `${contract} · 401`,
      tone: "warn",
      action: "sign-in",
    }
  }
  return {
    status,
    title: title ?? "Your session cannot read this",
    body:
      body ??
      `You are signed in, but this token lacks the grant for ${resource} reads. Signing in again with the same token will not change that. Ask an organization admin for a token with this permission.`,
    source: `${contract} · 403`,
    tone: "crit",
    action: "another-token",
  }
}

export function roleChipLabel(role: string | null | undefined): string {
  const value = role?.trim() || "session"
  return `${value} · agent lifecycle only`
}

export const SESSION_ENDED_COPY = {
  title: "Session ended",
  body: "This session was revoked, for example after a refresh token was reused. Sign in again. Your filters are kept in the URL.",
} as const

export const SESSION_EXPIRY_NOT_EXPOSED = {
  reason: "No operator contract reports the access cookie's expiry or the rotation window.",
  source: "operator.context.v1",
} as const


export function sessionExpiresLabel(minutes: number): string {
  return `Session expires in ${minutes} min, renews on activity`
}
