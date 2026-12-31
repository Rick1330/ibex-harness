import { execFileSync } from "node:child_process"
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs"
import { basename, dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import type { Page } from "@playwright/test"

import {
  errorCodeOf,
  sourceIdentity,
  type AuthSession,
  type SourceIdentity,
} from "./real-auth-session"
import { BASE_URL, readStackState, type TenantState } from "./real-stack-journey"
import { currentTotpCode, parseOtpAuthUri, refusedTotpCode } from "./totp.mjs"

export { freshLiveTotpCode, nextTotpStepDelayMs } from "./totp.mjs"

/**
 * Harness plumbing for the nondev two-organisation agent mutation journey.
 *
 * Every helper talks to the real stack started by `real-stack.mjs` with
 * `IBEX_REAL_PROFILE=nondev`: staging AuthService with TOTP step-up enabled,
 * both owners enrolled through the internal `totp-enroll` CLI, the Python API
 * over TLS, the Nuxt Console and its Nitro BFF.
 *
 * Secrets discipline: the otpauth URI (and its base32 secret), PATs, session
 * cookies, step-up proofs, and the TOTP master key are never logged, asserted
 * against, or written to evidence. The evidence file carries statuses, error
 * codes, booleans, counts, and action names: no tenant, actor/user, or agent
 * identifiers or secrets. The launcher `runId` correlation UUID is the only
 * UUID retained.
 */

const here = dirname(fileURLToPath(import.meta.url))
const apiDir = resolve(here, "..", "..", "..", "services", "api")
const auditHelper = join(here, "real-agent-audit-query.py")

export type MutationTenant = TenantState & {
  totpUriFile?: string
  totpEnrolled?: boolean
}

export type MutationStackState = {
  runId: string
  baseURL: string
  profile?: string
  environment?: string
  totpEnabled?: boolean
  tenants: MutationTenant[]
}

export type AuditSummary = {
  entries: number
  first_seq: number | null
  last_seq: number | null
  continuity_ok: boolean
}

export type AuditPayload = {
  agent_id: string | null
  action: string | null
  status_after: string | null
  step_up_jti_present: boolean
  idempotency_keyed: boolean | null
}

export type AuditQueryRow = {
  seq: number
  action: string
  purpose: string | null
  policy_result: string | null
  object_type: string | null
  object_id: string | null
  request_id_present: boolean
  payload_keys: string[]
  payload: AuditPayload
}

export type AuditQueryResult = {
  org_id: string
  agent_id: string
  foreign_org_id: string
  read_only: boolean
  total_rows: number
  rows: AuditQueryRow[]
  foreign_org_rows_referencing_agent: number
}

export type BffResponse = { status: number; text: string; json: unknown }

export function readMutationState(): MutationStackState {
  return readStackState() as unknown as MutationStackState
}

function stateDir(): string {
  const dir = process.env.IBEX_REAL_STATE_DIR?.trim()
  if (!dir) {
    throw new Error("IBEX_REAL_STATE_DIR is not set; run via e2e/playwright.real-mutation.config.ts")
  }
  return dir
}

/** Read a tenant's enrolled shared secret; never log the URI or the secret. */
export function readTenantTotpSecret(tenant: MutationTenant): string {
  const file = tenant.totpUriFile ?? join(stateDir(), `${tenant.key}.totp.uri`)
  if (!existsSync(file)) {
    throw new Error(`${tenant.key} TOTP enrollment URI file is missing`)
  }
  const uri = readFileSync(file, "utf8").trim()
  if (uri === "") throw new Error(`${tenant.key} TOTP enrollment URI file is empty`)
  return parseOtpAuthUri(uri).secret
}

export function liveTotpCode(secret: string, nowMs?: number): string {
  return currentTotpCode(secret, nowMs)
}

export function refusedCode(secret: string, nowMs?: number): string {
  return refusedTotpCode(secret, { timestampMs: nowMs })
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object"
    ? (value as Record<string, unknown>)
    : undefined
}

function parseJson(text: string): unknown {
  if (text.length === 0) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

export function agentActionPath(agentId: string, action: string): string {
  return `/api/operator/agents/${encodeURIComponent(agentId)}/${action}`
}

export function mutationHeaders(
  session: AuthSession,
  refererPath: string,
): Record<string, string> {
  return {
    "x-csrf-token": session.csrf,
    origin: BASE_URL,
    referer: `${BASE_URL}${refererPath}`,
  }
}

export async function readBffAgent(session: AuthSession, agentId: string): Promise<BffResponse> {
  const response = await session.context.request.get(`/api/operator/agents/${agentId}`)
  const text = await response.text()
  return { status: response.status(), text, json: parseJson(text) }
}

/** The deletion-evidence audit summary through the BFF (no payload is returned). */
export async function readBffAuditSummary(session: AuthSession): Promise<AuditSummary> {
  const response = await session.context.request.get("/api/operator/evidence/deletions")
  const body = parseJson(await response.text())
  if (response.status() !== 200) {
    throw new Error(`BFF deletion evidence returned ${response.status()}`)
  }
  const audit = asRecord(asRecord(body)?.audit)
  if (
    !audit ||
    typeof audit.entries !== "number" ||
    typeof audit.continuity_ok !== "boolean" ||
    !(audit.first_seq === null || typeof audit.first_seq === "number") ||
    !(audit.last_seq === null || typeof audit.last_seq === "number")
  ) {
    throw new Error("BFF deletion evidence returned no audit summary")
  }
  return {
    entries: audit.entries,
    first_seq: audit.first_seq,
    last_seq: audit.last_seq,
    continuity_ok: audit.continuity_ok,
  }
}

/**
 * Call the read-only Python helper that reads the ledger rows for one agent.
 * The DSN is inherited from the environment (never argv) and no secret is
 * returned or printed.
 */
export function queryAgentAudit(args: {
  orgId: string
  agentId: string
  foreignOrgId: string
}): AuditQueryResult {
  let stdout: string
  try {
    stdout = execFileSync(
      "uv",
      [
        "run",
        "--directory",
        apiDir,
        "python",
        auditHelper,
        "--org-id",
        args.orgId,
        "--agent-id",
        args.agentId,
        "--foreign-org-id",
        args.foreignOrgId,
      ],
      {
        encoding: "utf8",
        timeout: 120_000,
        maxBuffer: 8 * 1024 * 1024,
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env },
      },
    )
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    throw new Error(`agent audit query failed: ${message}`, { cause: error })
  }
  const parsed = parseJson(stdout)
  const result = asRecord(parsed)
  if (
    !result ||
    !Array.isArray(result.rows) ||
    typeof result.total_rows !== "number" ||
    typeof result.foreign_org_rows_referencing_agent !== "number"
  ) {
    throw new Error("agent audit query returned an unexpected payload")
  }
  return parsed as AuditQueryResult
}

export async function openAgentDetail(page: Page, agentId: string): Promise<void> {
  await page.goto(`/agents/${agentId}`)
}

export function errorCode(value: unknown): string | undefined {
  return errorCodeOf(value)
}

// ---------------------------------------------------------------------------
// Evidence
// ---------------------------------------------------------------------------

/** The five scenarios this proof must complete for a `complete` run. */
export const MUTATION_EXPECTED_SCENARIOS = [
  "s1_nondev_totp_enabled",
  "s2_owners_enrolled",
  "s3_wrong_code_refused",
  "s4_lifecycle_actions_audited",
  "s5_cross_org_mutation_refused",
] as const

const evidence: Record<string, unknown> = {}
const failedTests = new Set<string>()
let evidenceBase: Record<string, unknown> = {}

function runId(): string {
  const id = readMutationState().runId
  if (typeof id !== "string" || id.trim() === "") {
    throw new Error("the real stack state.json has no runId; the launcher must mint one per run")
  }
  return id
}

export function setMutationEvidenceBase(base: Record<string, unknown>): void {
  evidenceBase = { ...evidenceBase, runId: runId(), ...base }
}

export function recordMutationScenario(name: string, values: Record<string, unknown>): void {
  evidence[name] = { runId: runId(), ...values }
  writeMutationEvidence()
}

export function recordMutationTestOutcome(title: string): void {
  failedTests.add(title)
  writeMutationEvidence()
}

function evidencePath(): string {
  const explicit = process.env.IBEX_REAL_EVIDENCE_FILE?.trim()
  if (explicit) return explicit
  return join(here, ".evidence", `real-mutation-${basename(stateDir())}.json`)
}

function readExistingEvidence(path: string): Record<string, unknown> {
  try {
    return asRecord(JSON.parse(readFileSync(path, "utf8"))) ?? {}
  } catch {
    return {}
  }
}

const MIN_FORBIDDEN_LENGTH = 6
const registeredForbidden = new Set<string>()

/** Register a per-run value (for example a submitted TOTP code) that must not reach evidence. */
export function forbidEvidenceValue(value: string): void {
  const trimmed = typeof value === "string" ? value.trim() : ""
  if (trimmed.length >= MIN_FORBIDDEN_LENGTH) registeredForbidden.add(trimmed)
}

function readSecretIfPresent(path: string | undefined): string {
  if (!path || !existsSync(path)) return ""
  try {
    return readFileSync(path, "utf8").trim()
  } catch {
    return ""
  }
}

function tenantForbiddenValues(tenant: MutationTenant): string[] {
  const values: string[] = [tenant.orgId, tenant.userId, tenant.agentId]
  values.push(readSecretIfPresent(tenant.patFile))
  const uriFile = tenant.totpUriFile ?? join(stateDir(), `${tenant.key}.totp.uri`)
  const uri = readSecretIfPresent(uriFile)
  if (uri !== "") {
    values.push(uri)
    try {
      values.push(parseOtpAuthUri(uri).secret)
    } catch {
      // A malformed URI still contributes its raw value; the error never echoes it.
    }
  }
  return values
}

function forbiddenEvidenceValues(): string[] {
  const values = [...registeredForbidden]
  for (const tenant of readMutationState().tenants ?? []) {
    values.push(...tenantForbiddenValues(tenant))
  }
  return values
}

/**
 * Refuse to write evidence that contains a tenant/actor/agent identifier or a
 * secret. The error names no value, so a leaked secret never reaches a log.
 */
export function assertEvidenceSanitized(
  payload: unknown,
  forbiddenValues: Iterable<string>,
): void {
  const serialized = JSON.stringify(payload)
  if (typeof serialized !== "string") {
    throw new Error("mutation evidence payload is not serializable")
  }
  for (const raw of forbiddenValues) {
    const value = typeof raw === "string" ? raw.trim() : ""
    if (value.length < MIN_FORBIDDEN_LENGTH) continue
    if (serialized.includes(value)) {
      throw new Error("mutation evidence contains a forbidden identifier or secret")
    }
  }
}

export function writeMutationEvidence(): string {
  const path = evidencePath()
  const currentRunId = runId()
  mkdirSync(dirname(path), { recursive: true })
  const existing = readExistingEvidence(path)
  const existingScenarios = asRecord(existing.scenarios) ?? {}
  const sameRunScenarios = Object.fromEntries(
    Object.entries(existingScenarios).filter(
      ([, value]) => asRecord(value)?.runId === currentRunId,
    ),
  )
  const sameRun = existing.runId === currentRunId
  const scenarios = { ...sameRunScenarios, ...evidence }
  const completedScenarios = Object.keys(scenarios).sort()
  const missingScenarios = MUTATION_EXPECTED_SCENARIOS.filter((name) => !(name in scenarios))
  const sameRunFailedTests =
    sameRun && Array.isArray(existing.failedTests)
      ? existing.failedTests.filter((title: unknown): title is string => typeof title === "string")
      : []
  const allFailedTests = Array.from(new Set([...sameRunFailedTests, ...failedTests])).sort()
  const runStatus =
    completedScenarios.length === 0
      ? "aborted"
      : completedScenarios.length === MUTATION_EXPECTED_SCENARIOS.length &&
          missingScenarios.length === 0 &&
          allFailedTests.length === 0
        ? "complete"
        : "partial"
  const payload = {
    ...(sameRun ? existing : {}),
    ...evidenceBase,
    runId: currentRunId,
    runStatus,
    expectedScenarios: [...MUTATION_EXPECTED_SCENARIOS],
    completedScenarios,
    missingScenarios,
    failedTests: allFailedTests,
    scenarios,
  }
  assertEvidenceSanitized(payload, forbiddenEvidenceValues())
  writeFileSync(path, `${JSON.stringify(payload, null, 2)}\n`, { mode: 0o600 })
  chmodSync(path, 0o600)
  return path
}

function headCommit(): string | undefined {
  try {
    const commit = execFileSync("git", ["-C", here, "rev-parse", "HEAD"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim()
    return /^[0-9a-f]{40}$/i.test(commit) ? commit : undefined
  } catch {
    return undefined
  }
}

/**
 * Source identity when this worktree can hash every untracked entry. A symlinked
 * dependency directory (the fixture shares node_modules from another worktree)
 * is not a readable file, so the identity is reported as unavailable — with the
 * HEAD commit where git can still report it — instead of failing the journey
 * before its first assertion.
 */
export function mutationSourceIdentity(): {
  identity?: SourceIdentity
  commit?: string
  unavailable: boolean
} {
  try {
    return { identity: sourceIdentity(), unavailable: false }
  } catch {
    return { commit: headCommit(), unavailable: true }
  }
}
