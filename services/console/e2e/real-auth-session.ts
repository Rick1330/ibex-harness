import { execFileSync } from "node:child_process"
import { createHash, verify as cryptoVerify, type Hash } from "node:crypto"
import {
  chmodSync,
  closeSync,
  mkdirSync,
  openSync,
  readFileSync,
  readSync,
  rmSync,
  writeFileSync,
} from "node:fs"
import { connect as http2Connect } from "node:http2"
import { request as httpsRequest } from "node:https"
import { tmpdir } from "node:os"
import { basename, dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import type { Browser, BrowserContext, Page } from "@playwright/test"
import {
  ACCESS_COOKIE,
  BASE_URL,
  CSRF_COOKIE,
  REFRESH_COOKIE,
  capModuleRequests,
  cookieValue,
  readPat,
  readStackState,
  requiredString,
  signIn,
  type TenantState,
} from "./real-stack-journey"

/**
 * Harness plumbing for the real Auth-owned session proof.
 *
 * Every helper here talks to the real stack started by `real-stack.mjs` with
 * `IBEX_REAL_PROFILE=nondev`: staging AuthService and API, RS256 sessions issued
 * by AuthService over TLS gRPC. Nothing is mocked.
 *
 * Secrets discipline: PATs, access/refresh/CSRF values, the lifecycle credential
 * and key material are read only to be sent, and are never logged, asserted
 * against, or written to the evidence file. Callers compare token values as
 * booleans. The evidence file carries statuses, error codes, org ids, the
 * permission mask and booleans.
 */

/** Origin the Python API listens on, served over the fixture's one-day CA. */
export const API_URL = "https://127.0.0.1:8010"
/** AuthService gRPC listener, TLS with the fixture leaf signed by the fixture CA. */
const AUTH_GRPC_URL = "https://127.0.0.1:9091"

const here = dirname(fileURLToPath(import.meta.url))

export type NonDevStackState = {
  profile?: string
  environment?: string
  authPid?: number | null
}

export type AccessClaims = {
  org_id?: unknown
  permissions?: unknown
  sub?: unknown
  session_kind?: unknown
}

export type AuthSession = {
  context: BrowserContext
  page: Page
  access: string
  refresh: string
  csrf: string
  setCookies: string[]
}

export type ApiResponse = {
  status: number
  headers: Record<string, string | string[] | undefined>
  text: string
  json: unknown
}

export type CookieFlags = {
  httpOnly: boolean
  secure: boolean
  sameSite: string | undefined
  path: string | undefined
}

function stateDir(): string {
  const dir = process.env.IBEX_REAL_STATE_DIR?.trim()
  if (!dir) {
    throw new Error("IBEX_REAL_STATE_DIR is not set; run via e2e/playwright.real-auth.config.ts")
  }
  return dir
}

function readCaCertificate(): Buffer {
  return readFileSync(join(stateDir(), "server.crt"))
}

/** The fixture-generated RS256 public key, a 0644 file beside the state. */
export function readSessionPublicKey(): string {
  return readFileSync(join(stateDir(), "session-signing.pub"), "utf8")
}

/**
 * A tenant's per-run lifecycle credential, written 0600 by the launcher as
 * `lifecycle.<tenantKey>.token` for the org-fence proof. The tenant key is
 * constrained to a safe filename token so a caller cannot escape the state
 * directory.
 */
export function readLifecycleToken(tenantKey: string): string {
  if (!/^[a-z0-9_-]+$/.test(tenantKey)) {
    throw new Error("tenant key must be a safe filename token for the lifecycle token lookup")
  }
  return readFileSync(join(stateDir(), `lifecycle.${tenantKey}.token`), "utf8").trim()
}

/**
 * The stable freeze marker the launcher reads at startup; must match
 * `real-stack.mjs`. It is deliberately outside the per-run state directory,
 * which is mkdtemp'd fresh each run: a marker inside it would be stranded where
 * the next start never looks, leaving Auth stopped with its ports bound.
 */
const AUTH_FREEZE_MARKER = join(tmpdir(), "ibex-real-stack-auth-frozen.json")

/** Field 22 of `/proc/<pid>/stat`, read before the uncatchable SIGSTOP. */
function processStartTime(pid: number): string {
  const stat = readFileSync(`/proc/${pid}/stat`, "utf8")
  const close = stat.lastIndexOf(")")
  const fields = close < 0 ? [] : stat.slice(close + 2).trim().split(/\s+/)
  const startTime = fields[19]
  if (startTime === undefined) throw new Error(`could not read the start time of pid ${pid}`)
  return startTime
}

/**
 * Record the frozen Auth immediately before SIGSTOP: the pid, the pid's start
 * time (so a recycled pid is never resumed), the state directory that froze it,
 * and the launcher that owns the freeze. If the run is hard-killed inside the
 * freeze window the marker survives at the stable path, and the next fixture
 * start resumes Auth and deletes it. A different launcher that starts while this
 * one is still alive leaves the marker alone. Written 0600.
 */
export function markAuthFrozen(pid: number): void {
  const stack = readStackState() as {
    launcherPid?: number
    launcherStartTime?: string
  }
  const marker = {
    pid,
    startTime: processStartTime(pid),
    stateDir: stateDir(),
    at: new Date().toISOString(),
    launcherPid: stack.launcherPid,
    launcherStartTime: stack.launcherStartTime,
  }
  writeFileSync(AUTH_FREEZE_MARKER, `${JSON.stringify(marker)}\n`, { mode: 0o600 })
  chmodSync(AUTH_FREEZE_MARKER, 0o600)
}

/** Delete the marker after a normal SIGCONT so startup never signals a stale pid. */
export function clearAuthFreezeMarker(): void {
  rmSync(AUTH_FREEZE_MARKER, { force: true })
}

function decodeJwtSegment(segment: string): unknown {
  const padded = segment + "=".repeat((4 - (segment.length % 4)) % 4)
  return JSON.parse(Buffer.from(padded, "base64url").toString("utf8"))
}

/** The JWT header, decoded without verification (used only for the alg assertion). */
export function decodeJwtHeader(token: string): Record<string, unknown> {
  const [header] = token.split(".")
  return decodeJwtSegment(header) as Record<string, unknown>
}

/** The JWT payload, decoded without verification (used only for observed claims). */
export function decodeAccessClaims(token: string): AccessClaims {
  const parts = token.split(".")
  if (parts.length !== 3) throw new Error("session token is not a three-segment JWT")
  return decodeJwtSegment(parts[1]) as AccessClaims
}

/** Verify the access token's RS256 signature against the fixture public key. */
export function verifyAccessTokenRs256(token: string, publicKeyPem: string): boolean {
  const parts = token.split(".")
  if (parts.length !== 3) return false
  const signingInput = Buffer.from(`${parts[0]}.${parts[1]}`, "ascii")
  const signature = Buffer.from(parts[2], "base64url")
  try {
    return cryptoVerify("RSA-SHA256", signingInput, publicKeyPem, signature)
  } catch {
    return false
  }
}

/**
 * Whether a permission bit is set, using BigInt arithmetic because the owner
 * mask carries bits above 31 where JavaScript's 32-bit bitwise operators
 * silently truncate.
 */
export function hasPermissionBit(mask: number, bit: number): boolean {
  const divisor = 2n ** BigInt(bit)
  return (BigInt(mask) / divisor) % 2n === 1n
}

/** Open a browser context, sign in through the real form, and read the cookies. */
export async function loginTenant(browser: Browser, tenant: TenantState): Promise<AuthSession> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true })
  await capModuleRequests(context)
  const page = await context.newPage()
  page.setDefaultTimeout(30_000)
  page.setDefaultNavigationTimeout(45_000)
  const setCookies = await signIn(page, tenant, readPat(tenant))
  const access = requiredString(
    await cookieValue(context, ACCESS_COOKIE),
    "login set no access cookie",
  )
  const refresh = requiredString(
    await cookieValue(context, REFRESH_COOKIE),
    "login set no refresh cookie",
  )
  const csrf = requiredString(await cookieValue(context, CSRF_COOKIE), "login set no CSRF cookie")
  return { context, page, access, refresh, csrf, setCookies }
}

export async function closeSession(session: AuthSession): Promise<void> {
  await session.context.close()
}

/** The first `Set-Cookie` header for `name`, or undefined when login did not set it. */
export function setCookieFor(setCookies: string[], name: string): string | undefined {
  return setCookies.find((cookie) => cookie.split(";", 1)[0]?.trim().startsWith(`${name}=`))
}

/** Parse the flags on one `Set-Cookie` value; the value itself is not returned. */
export function cookieFlags(setCookie: string): CookieFlags {
  // Split on `;`, trim each attribute, and compare complete names
  // case-insensitively. `SecureDisabled` and `HttpOnlyDisabled` must not satisfy
  // `Secure` or `HttpOnly`, and a front-end that omits the space after `;` must
  // still parse.
  const attributes = new Map<string, string | true>()
  for (const part of setCookie.split(";").slice(1)) {
    const trimmed = part.trim()
    if (trimmed === "") continue
    const separator = trimmed.indexOf("=")
    const name = (separator < 0 ? trimmed : trimmed.slice(0, separator)).trim().toLowerCase()
    if (name === "") continue
    attributes.set(name, separator < 0 ? true : trimmed.slice(separator + 1).trim())
  }
  const sameSite = attributes.get("samesite")
  const path = attributes.get("path")
  return {
    httpOnly: attributes.has("httponly"),
    secure: attributes.has("secure"),
    sameSite: typeof sameSite === "string" ? sameSite.toLowerCase() : undefined,
    path: typeof path === "string" ? path : undefined,
  }
}

function firstValue(value: string | string[] | undefined): string | undefined {
  if (Array.isArray(value)) return value[0]
  return value
}

/** Read one cookie's value out of a response's `Set-Cookie` headers. */
export function responseCookieValue(
  headers: Record<string, string | string[] | undefined>,
  name: string,
): string | undefined {
  const raw = headers["set-cookie"]
  const list = Array.isArray(raw) ? raw : raw ? [raw] : []
  for (const cookie of list) {
    const pair = firstValue(cookie)?.split(";", 1)[0] ?? ""
    const separator = pair.indexOf("=")
    if (separator < 0) continue
    if (pair.slice(0, separator).trim() !== name) continue
    const value = pair.slice(separator + 1).trim()
    if (value) return value
  }
  return undefined
}

/** Build the `Cookie` header for a direct API call. */
export function sessionCookieHeader(parts: {
  access?: string
  refresh?: string
  csrf?: string
}): string {
  const pairs: string[] = []
  if (parts.access) pairs.push(`${ACCESS_COOKIE}=${parts.access}`)
  if (parts.refresh) pairs.push(`${REFRESH_COOKIE}=${parts.refresh}`)
  if (parts.csrf) pairs.push(`${CSRF_COOKIE}=${parts.csrf}`)
  return pairs.join("; ")
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : undefined
}

/** Extract an error code from the API envelope or a BFF `createError` body. */
export function errorCodeOf(value: unknown): string | undefined {
  const root = asRecord(value)
  const direct = asRecord(root?.error)
  if (typeof direct?.code === "string") return direct.code
  const data = asRecord(root?.data)
  const nested = asRecord(data?.error)
  if (typeof nested?.code === "string") return nested.code
  return typeof data?.code === "string" ? data.code : undefined
}

function parseJson(text: string): unknown {
  if (text.length === 0) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

/**
 * Call the Python API directly over Node `https` with the fixture CA.
 *
 * Replay, logout and the auth-down leg bypass the Console BFF on purpose: the
 * BFF's rotation cache would mask a replayed refresh token, and its fetch
 * timeout would turn a frozen AuthService into a transport error instead of the
 * API's own 503.
 */
export function apiRequest(
  path: string,
  options: {
    method?: string
    cookie?: string
    csrf?: string
    origin?: string
    body?: unknown
    timeoutMs?: number
  } = {},
): Promise<ApiResponse> {
  const headers: Record<string, string> = { Accept: "application/json" }
  if (options.cookie) headers.Cookie = options.cookie
  if (options.csrf) headers["X-CSRF-Token"] = options.csrf
  if (options.origin) headers.Origin = options.origin
  let payload: string | undefined
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json"
    payload = JSON.stringify(options.body)
  }
  return new Promise((resolve, reject) => {
    const request = httpsRequest(
      `${API_URL}${path}`,
      {
        method: options.method ?? "GET",
        ca: readCaCertificate(),
        rejectUnauthorized: true,
        headers,
        timeout: options.timeoutMs ?? 20_000,
      },
      (response) => {
        let text = ""
        response.setEncoding("utf8")
        response.on("data", (chunk: string) => {
          text += chunk
        })
        // A reset after the response headers arrive surfaces here, not on the
        // request. Without these handlers the promise is never settled.
        response.on("error", reject)
        response.on("aborted", () => reject(new Error("operator API response aborted")))
        response.on("end", () => {
          resolve({
            status: response.statusCode ?? 0,
            headers: response.headers,
            text,
            json: parseJson(text),
          })
        })
      },
    )
    request.on("error", reject)
    request.on("timeout", () => request.destroy(new Error("operator API request timed out")))
    if (payload !== undefined) request.write(payload)
    request.end()
  })
}

function encodeVarint(value: number): Buffer {
  const bytes: number[] = []
  let remaining = value
  do {
    const byte = remaining % 128
    remaining = Math.floor(remaining / 128)
    bytes.push(remaining > 0 ? byte + 128 : byte)
  } while (remaining > 0)
  return Buffer.from(bytes)
}

function validateSessionRequest(accessToken: string): Buffer {
  const token = Buffer.from(accessToken, "utf8")
  const payload = Buffer.concat([Buffer.from([0x0a]), encodeVarint(token.length), token])
  const frame = Buffer.alloc(5)
  frame.writeUInt32BE(payload.length, 1)
  return Buffer.concat([frame, payload])
}

function grpcMetadataValue(headers: Record<string, unknown>, key: string): string | undefined {
  const value = headers[key]
  if (Array.isArray(value)) return value[0]
  return typeof value === "string" ? value : undefined
}

/**
 * Present a lifecycle `ValidateOperatorSession` call with an explicit expected
 * org, over the real TLS gRPC listener, to prove AuthService's org fence.
 *
 * The API always derives the expected org from the token it is acting on, so a
 * wrong-org assertion can only be made by calling the lifecycle method directly.
 * Returns the numeric gRPC status (7 = PERMISSION_DENIED).
 */
export function authValidateWithExpectedOrg(args: {
  accessToken: string
  expectedOrg: string
  lifecycleToken: string
}): Promise<{ status: number; message: string | undefined }> {
  return new Promise((resolve, reject) => {
    const client = http2Connect(AUTH_GRPC_URL, {
      ca: readCaCertificate(),
      rejectUnauthorized: true,
    })
    let settled = false
    let sawStatus = false
    const timer = setTimeout(() => fail(new Error("auth gRPC org-fence probe timed out"), true), 10_000)
    const finish = (value: { status: number; message: string | undefined }): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      client.destroy()
      resolve(value)
    }
    const fail = (error: Error, destroy = false): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      // A timeout leaves the HTTP/2 session open if it is only closed, so the
      // timeout path destroys it. Every settle drains the probe session.
      if (destroy) client.destroy()
      else client.close()
      reject(error)
    }
    const finishFromMetadata = (headers: Record<string, unknown>): void => {
      const raw = grpcMetadataValue(headers, "grpc-status")
      if (raw === undefined) return
      const trimmed = raw.trim()
      // An empty or non-numeric status is an incomplete response. `Number("")`
      // is 0, which would otherwise count as a successful call.
      if (trimmed === "" || !/^-?\d+$/.test(trimmed)) {
        fail(new Error("auth gRPC org-fence probe returned an empty or non-numeric grpc-status"))
        return
      }
      sawStatus = true
      finish({ status: Number(trimmed), message: grpcMetadataValue(headers, "grpc-message") })
    }
    client.on("error", fail)
    const stream = client.request({
      ":method": "POST",
      ":path": "/ibex.auth.v1.AuthService/ValidateOperatorSession",
      "content-type": "application/grpc",
      te: "trailers",
      "x-ibex-service-token": args.lifecycleToken,
      "x-ibex-expected-org": args.expectedOrg,
    })
    stream.on("response", finishFromMetadata)
    stream.on("trailers", finishFromMetadata)
    stream.on("error", fail)
    stream.on("end", () => {
      if (settled) return
      // An explicit grpc-status is required. A stream that ends without one is
      // an incomplete response, not a successful call; counting it as 0 would
      // let the positive control pass on a truncated RPC.
      if (!sawStatus) {
        fail(new Error("auth gRPC org-fence probe ended without a grpc-status"))
        return
      }
      finish({ status: 0, message: undefined })
    })
    stream.end(validateSessionRequest(args.accessToken))
  })
}

/**
 * What git commands mean in this module: a trimmed UTF-8 answer or the raw bytes.
 *
 * `cwd` defaults to this module's directory; tests point it at a throwaway
 * repository. The untracked scan always runs at the repository root, because
 * `git ls-files` prints paths relative to its own working directory.
 *
 * Every failure is loud. Source identity must never quietly become `unknown`:
 * a run that cannot name its source has not produced durable evidence.
 */
function gitText(args: string[], cwd: string = here): string {
  try {
    return execFileSync("git", ["-C", cwd, ...args], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim()
  } catch {
    throw new Error(`could not determine source identity: git ${args.join(" ")} failed`)
  }
}

function gitBytes(args: string[], cwd: string = here): Buffer {
  try {
    return execFileSync("git", ["-C", cwd, ...args], {
      stdio: ["ignore", "pipe", "ignore"],
    })
  } catch {
    throw new Error(`could not determine source identity: git ${args.join(" ")} failed`)
  }
}

function repoRoot(cwd: string): string {
  const root = gitText(["rev-parse", "--show-toplevel"], cwd)
  if (root === "") {
    throw new Error("could not determine source identity: git rev-parse --show-toplevel was empty")
  }
  return root
}

/** Hash one file's raw bytes in bounded chunks; content is never decoded as text. */
function hashFileBytes(digest: Hash, path: string): void {
  const handle = openSync(path, "r")
  const chunk = Buffer.allocUnsafe(64 * 1024)
  try {
    for (;;) {
      const bytesRead = readSync(handle, chunk, 0, chunk.length, null)
      if (bytesRead === 0) break
      digest.update(chunk.subarray(0, bytesRead))
    }
  } finally {
    closeSync(handle)
  }
}

export type SourceIdentity = {
  commit: string
  worktree: "clean" | "dirty"
  sourceDigest?: {
    algorithm: "sha256"
    covers: string
    value: string
  }
}

const SOURCE_DIGEST_COVERS =
  "sha256 over `git diff --binary HEAD`, then every untracked, non-ignored " +
  "file's repo-root-relative path, one NUL byte, and raw bytes, in sorted path order"

export type SourceIdentityOptions = {
  /** A directory inside the repository to identify; defaults to this module's directory. */
  cwd?: string
}

/**
 * The exact source that ran.
 *
 * A clean tree records only the committed SHA. A dirty tree is supported, but
 * must not masquerade as a commit: it records the base SHA plus a SHA-256 digest
 * of the working tree. The digest covers tracked and staged changes against
 * HEAD (`git diff --binary HEAD`) and every untracked, non-ignored file's
 * repo-root-relative path and raw bytes, sorted by path. Ignored files are
 * excluded exactly as `git status` excludes them.
 */
export function sourceIdentity(options: SourceIdentityOptions = {}): SourceIdentity {
  const cwd = options.cwd ?? here
  const commit = gitText(["rev-parse", "HEAD"], cwd)
  if (!/^[0-9a-f]{40}$/i.test(commit)) {
    throw new Error(
      "could not determine source identity: git rev-parse HEAD did not return a full commit SHA",
    )
  }
  const status = gitText(["status", "--porcelain=v1", "--untracked-files=all"], cwd)
  if (status === "") return { commit, worktree: "clean" }

  const root = repoRoot(cwd)
  const digest = createHash("sha256")
  digest.update(gitBytes(["diff", "--binary", "HEAD"], cwd))
  // Run the untracked scan at the repository root, never through `-C` into a
  // subdirectory: `git ls-files` prints paths relative to its working directory,
  // so enumerating from this module's directory would omit every untracked file
  // outside it and would join its own relative paths onto the wrong root.
  const untracked = gitBytes(["ls-files", "--others", "--exclude-standard", "-z"], root)
    .toString("utf8")
    .split("\0")
    .filter((file) => file !== "")
    .sort()
  for (const file of untracked) {
    digest.update(Buffer.from(file, "utf8"))
    digest.update(Buffer.from([0]))
    hashFileBytes(digest, join(root, file))
  }
  return {
    commit,
    worktree: "dirty",
    sourceDigest: {
      algorithm: "sha256",
      covers: SOURCE_DIGEST_COVERS,
      value: digest.digest("hex"),
    },
  }
}

/** `GET /v1/operator/session/me` with an access cookie. */
export function fetchMe(access: string, timeoutMs?: number): Promise<ApiResponse> {
  return apiRequest("/v1/operator/session/me", {
    cookie: sessionCookieHeader({ access }),
    timeoutMs,
  })
}

/** `POST /v1/operator/session/refresh` with the refresh cookie and CSRF proof. */
export function refreshSession(session: {
  access?: string
  refresh: string
  csrf: string
}): Promise<ApiResponse> {
  return apiRequest("/v1/operator/session/refresh", {
    method: "POST",
    cookie: sessionCookieHeader({
      access: session.access,
      refresh: session.refresh,
      csrf: session.csrf,
    }),
    csrf: session.csrf,
    origin: BASE_URL,
  })
}

/** `POST /v1/operator/session/logout` with both tokens and the CSRF proof. */
export function logoutSession(session: AuthSession): Promise<ApiResponse> {
  return apiRequest("/v1/operator/session/logout", {
    method: "POST",
    cookie: sessionCookieHeader(session),
    csrf: session.csrf,
    origin: BASE_URL,
  })
}

/** The six scenarios this proof must complete for a `complete` run. */
export const EXPECTED_SCENARIOS = [
  "s1_login",
  "s2_rotation",
  "s3_replay",
  "s4_logout",
  "s5_two_orgs",
  "s6_auth_unavailable",
] as const

const evidence: Record<string, unknown> = {}
const failedTests = new Set<string>()
let evidenceBase: Record<string, unknown> = {}

/**
 * The launcher mints one run id per invocation and writes it to `state.json`.
 * A Playwright worker restart reads the same file and keeps accumulating, while
 * a new launcher reusing the same state directory writes a new id and starts a
 * new run. The directory name is deliberately not the id: callers may reuse
 * `IBEX_REAL_STATE_DIR` or `--state-dir` across runs.
 */
function runId(): string {
  const state = readStackState() as { runId?: unknown }
  const id = typeof state.runId === "string" ? state.runId.trim() : ""
  if (id === "") {
    throw new Error(
      "the real stack state.json has no runId; the launcher must mint one per run",
    )
  }
  return id
}

/** Attach run-level facts once they are known (org ids, permission mask). */
export function setEvidenceBase(base: Record<string, unknown>): void {
  evidenceBase = { ...evidenceBase, runId: runId(), ...base }
}

/**
 * Record one scenario's observed values and write the file immediately. A
 * worker restart must not lose a scenario that already passed. Never pass a
 * token, cookie, key or DSN.
 */
export function recordScenario(name: string, values: Record<string, unknown>): void {
  evidence[name] = { runId: runId(), ...values }
  writeEvidence()
}

/** Record a Playwright test that failed or timed out, and persist it at once. */
export function recordTestOutcome(title: string): void {
  failedTests.add(title)
  writeEvidence()
}

/**
 * One evidence file per state directory. The Playwright config hands every
 * worker the same `IBEX_REAL_STATE_DIR`, so a worker that restarts resolves the
 * same path and `writeEvidence` merges instead of orphaning the scenarios that
 * already passed. The run id inside the file, not its path, decides which
 * scenarios belong to the current run.
 */
function evidencePath(): string {
  const explicit = process.env.IBEX_REAL_EVIDENCE_FILE?.trim()
  if (explicit) return explicit
  return join(here, ".evidence", `real-auth-${basename(stateDir())}.json`)
}

function readExistingEvidence(path: string): Record<string, unknown> {
  try {
    return asRecord(JSON.parse(readFileSync(path, "utf8"))) ?? {}
  } catch {
    return {}
  }
}

/**
 * Write the evidence file outside the state directory, 0600. Existing scenarios
 * are merged by scenario key, so a run that fails part-way still records the
 * scenarios that passed instead of replacing them with only this worker's map.
 * Returns its path.
 */
export function writeEvidence(): string {
  const path = evidencePath()
  const currentRunId = runId()
  mkdirSync(dirname(path), { recursive: true })
  const existing = readExistingEvidence(path)
  const existingScenarios = asRecord(existing.scenarios) ?? {}
  // Only this run's scenarios may survive a merge. A scenario from a previous
  // run is stale even when the state directory was reused, so it is dropped
  // instead of being presented as a result of this run.
  const sameRunScenarios = Object.fromEntries(
    Object.entries(existingScenarios).filter(
      ([, value]) => asRecord(value)?.runId === currentRunId,
    ),
  )
  const sameRun = existing.runId === currentRunId
  const scenarios = { ...sameRunScenarios, ...evidence }
  const completedScenarios = Object.keys(scenarios).sort()
  const missingScenarios = EXPECTED_SCENARIOS.filter((name) => !(name in scenarios))
  const sameRunFailedTests =
    sameRun && Array.isArray(existing.failedTests)
      ? existing.failedTests.filter((title: unknown): title is string => typeof title === "string")
      : []
  const allFailedTests = Array.from(new Set([...sameRunFailedTests, ...failedTests])).sort()
  // A run with no recorded scenario is aborted. It is complete only when every
  // expected scenario completed and no test failed; anything else is partial, so
  // a failed run can never present as a finished six-scenario run.
  const runStatus =
    completedScenarios.length === 0
      ? "aborted"
      : completedScenarios.length === EXPECTED_SCENARIOS.length &&
          missingScenarios.length === 0 &&
          allFailedTests.length === 0
        ? "complete"
        : "partial"
  const payload = {
    // Run-level fields (org ids, permission mask) belong to one run. A new
    // launcher reusing the same evidence file must not inherit the previous
    // run's base when no scenario has called `setEvidenceBase` yet; only a
    // worker restart inside the current run may carry them forward.
    ...(sameRun ? existing : {}),
    ...evidenceBase,
    runId: currentRunId,
    runStatus,
    expectedScenarios: [...EXPECTED_SCENARIOS],
    completedScenarios,
    missingScenarios,
    failedTests: allFailedTests,
    scenarios,
  }
  writeFileSync(path, `${JSON.stringify(payload, null, 2)}\n`, { mode: 0o600 })
  chmodSync(path, 0o600)
  return path
}
