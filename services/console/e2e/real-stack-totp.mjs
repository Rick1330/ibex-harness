/**
 * TOTP enrollment for the nondev `real-stack.mjs` profile.
 *
 * After AuthService is ready, each tenant owner is enrolled through the
 * internal `totp-enroll` CLI: `begin` writes the `otpauth://` URI to a 0600 file
 * in the fixture state directory, this module reads it in-process to compute
 * one code, and `confirm` proves possession through a 0600 code file. The PAT,
 * URI, and code never appear in argv, stdout, or a log line.
 *
 * The URI file stays 0600 inside the fixture-owned 0700 state directory for the
 * mutation journey, which computes a live code per action from it. Teardown
 * removes the fixture-owned directory; the state file records only the path.
 */
import { chmodSync, existsSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { join } from "node:path"

import { parseOtpAuthUri, totpCode } from "./totp.mjs"

const ENROLL_TIMEOUT_MS = 180_000

/** The 0600 file that holds a tenant's otpauth URI for the current run. */
export function totpUriPath(stateDir, tenantKey) {
  return join(stateDir, `${tenantKey}.totp.uri`)
}

function codePathFor(stateDir, tenantKey) {
  return join(stateDir, `${tenantKey}.totp.code`)
}

function commonFlags({ authGrpcAddr, caFile, tenant }) {
  return [
    "-addr",
    authGrpcAddr,
    "-ca-file",
    caFile,
    "-pat-file",
    tenant.patFile,
    "-org-id",
    tenant.orgId,
    "-user-id",
    tenant.userId,
  ]
}

function runTotpEnroll({ run, cwd, flags, subcommand, extra, label, env }) {
  const args = [
    "-C",
    cwd,
    "run",
    "./services/auth/cmd/totp-enroll",
    subcommand,
    ...flags,
    ...extra,
  ]
  run("go", args, { cwd, env, label, timeout: ENROLL_TIMEOUT_MS })
}

function readEnrollmentUri(uriFile, tenantKey) {
  if (!existsSync(uriFile)) {
    throw new Error(`totp-enroll begin for ${tenantKey} did not write its URI file`)
  }
  chmodSync(uriFile, 0o600)
  return readFileSync(uriFile, "utf8").trim()
}

/**
 * Enroll one tenant owner. `run` is the launcher's redacting runner, so a CLI
 * failure keeps the launcher's error shape and never echoes a secret. Returns
 * the tenant with its `totpUriFile` and `totpEnrolled` state fields.
 */
export function enrollTotpForTenant({
  run,
  fail,
  log,
  repoRoot,
  stateDir,
  authGrpcAddr,
  caFile,
  tenant,
}) {
  const uriFile = totpUriPath(stateDir, tenant.key)
  const codeFile = codePathFor(stateDir, tenant.key)
  const flags = commonFlags({ authGrpcAddr, caFile, tenant })
  const env = { ...process.env }
  let confirmed = false
  try {
    runTotpEnroll({
      run,
      cwd: repoRoot,
      flags,
      subcommand: "begin",
      extra: ["-out", uriFile],
      label: `totp-enroll begin ${tenant.key}`,
      env,
    })
    const uri = readEnrollmentUri(uriFile, tenant.key)
    const parsed = parseOtpAuthUri(uri)
    const code = totpCode(parsed.secret, { digits: parsed.digits, period: parsed.period })
    writeFileSync(codeFile, `${code}\n`, { mode: 0o600 })
    chmodSync(codeFile, 0o600)
    runTotpEnroll({
      run,
      cwd: repoRoot,
      flags,
      subcommand: "confirm",
      extra: ["-code-file", codeFile],
      label: `totp-enroll confirm ${tenant.key}`,
      env,
    })
    confirmed = true
    log(`tenant ${tenant.key}: owner TOTP enrolled and confirmed`)
  } finally {
    rmSync(codeFile, { force: true })
    if (!confirmed) rmSync(uriFile, { force: true })
  }
  if (!existsSync(uriFile)) fail(`totp-enroll ${tenant.key} left no URI file for the journey`)
  return { ...tenant, totpEnrolled: true, totpUriFile: uriFile }
}

/** Enroll both owners in order and return the tenants with TOTP state fields. */
export function enrollTotpForTenants(options) {
  return options.tenants.map((tenant) =>
    enrollTotpForTenant({
      run: options.run,
      fail: options.fail,
      log: options.log,
      repoRoot: options.repoRoot,
      stateDir: options.stateDir,
      authGrpcAddr: options.authGrpcAddr,
      caFile: options.caFile,
      tenant,
    }),
  )
}
