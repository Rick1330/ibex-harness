/**
 * Non-development material for `real-stack.mjs`.
 *
 * Everything the `IBEX_REAL_PROFILE=nondev` profile needs and the
 * `development` profile never touches: the RS256 session and policy keys, the
 * CA-signed gRPC leaf, the per-run service tokens, the staging Auth and API
 * environments, the fixture-owned Redis port and Compose project, the Auth
 * server pid lookup, and the freeze marker that survives a hard-killed run.
 *
 * Kept out of `real-stack.mjs` so the launcher stays inside the file-size gate.
 * `real-stack.mjs` calls none of this in the `development` profile.
 */
import { spawnSync } from "node:child_process"
import { randomBytes } from "node:crypto"
import { chmodSync, existsSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { basename, join, resolve } from "node:path"

export const NONDEV_ENVIRONMENT = "staging"
/**
 * Compose project owned by the fixture's Redis container. Pinned only for Redis,
 * so a hard kill leaves only that container; PostgreSQL keeps the compose file's
 * default project.
 */
export const COMPOSE_PROJECT = "ibex-real-e2e"
const DEFAULT_REDIS_PORT = 6380

function log(message) {
  console.log(`[real-stack] ${message}`)
}

/**
 * Shared by `real-stack.mjs` and `real-stack-compose.mjs` so the launcher, the
 * compose front-end, and the non-development material run one implementation.
 */
export function sleep(ms) {
  return new Promise((resolvePromise) => setTimeout(resolvePromise, ms))
}

/** True when `name` resolves on PATH. */
export function commandExists(name) {
  return spawnSync("which", [name], { encoding: "utf8" }).status === 0
}

// ---------------------------------------------------------------------------
// Redis port and Compose ownership
// ---------------------------------------------------------------------------

/**
 * Resolve the Redis host port once. Compose interpolates `REDIS_PORT` from the
 * shell before its `--env-file`, so the launcher and the clients must agree on
 * one value: reading the shell here and passing it back to every compose call
 * keeps the published port and the probed port the same.
 */
export function resolveRedisPort(environ = process.env) {
  const raw = environ.REDIS_PORT?.trim()
  if (!raw) return DEFAULT_REDIS_PORT
  const port = Number(raw)
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`REDIS_PORT must be an integer between 1 and 65535, got ${raw}`)
  }
  return port
}

/**
 * The environment every compose invocation must share. The Redis port is
 * validated and pinned only when a caller supplies one: the development profile
 * never starts Redis, so an invalid REDIS_PORT must not fail a run that only
 * uses a reachable PostgreSQL.
 */
export function composeEnvironment(environ = process.env, redisPort) {
  if (redisPort === undefined) return { ...environ }
  return { ...environ, REDIS_PORT: String(redisPort) }
}

// ---------------------------------------------------------------------------
// Freeze marker
// ---------------------------------------------------------------------------

export const AUTH_FREEZE_MARKER_NAME = "ibex-real-stack-auth-frozen.json"

/** The freeze marker's stable path. `baseDir` is injectable for tests and proofs. */
export function authFreezeMarkerPath(baseDir = tmpdir()) {
  return join(baseDir, AUTH_FREEZE_MARKER_NAME)
}

export const PROC_ROOT = "/proc"

// Field 22 of /proc/<pid>/stat: the process start time in clock ticks. Comparing
// it rules out a pid recycled by an unrelated process between the freeze and the
// resume. `comm` can contain spaces and parentheses, so split only after the last
// `)`: the fields that follow begin at field 3, which makes field 22 index 19.
// Returns null when the process is gone or /proc is unreadable. `procRoot` is
// injectable so a proof can point this at a missing path.
export function processStartTime(pid, procRoot = PROC_ROOT) {
  let stat
  try {
    stat = readFileSync(`${procRoot}/${pid}/stat`, "utf8")
  } catch {
    return null
  }
  const close = stat.lastIndexOf(")")
  if (close < 0) return null
  const fields = stat.slice(close + 2).trim().split(/\s+/)
  return fields[19] ?? null
}

/** Whether this host exposes a readable /proc, i.e. the start-time check exists. */
export function procStartTimeAvailable(procRoot = PROC_ROOT) {
  try {
    readFileSync(`${procRoot}/self/stat`, "utf8")
    return true
  } catch {
    return false
  }
}

/**
 * The identity of a process for ownership checks, and how strong that identity
 * is. Where /proc exists (Linux, WSL) `startTime` is field 22 of
 * /proc/<pid>/stat and the strict start-time check applies: a pid the kernel
 * recycled carries a different start time and is rejected. Where /proc does not
 * exist (macOS, the BSDs, Windows) the start time is unavailable, so this returns
 * `startTime: null` with `pidOnly: true`: ownership falls back to pid liveness
 * (`process.kill(pid, 0)` in `pidIsAlive`). That guarantee is weaker, because a
 * recycled pid keeps the marker's shape and reads as the same process; the
 * stricter check applies automatically on any host that has /proc.
 */
export function processIdentity(pid, procRoot = PROC_ROOT) {
  const startTime = processStartTime(pid, procRoot)
  if (startTime !== null) return { startTime, pidOnly: false }
  return { startTime: null, pidOnly: !procStartTimeAvailable(procRoot) }
}

/** Whether a pid exists, working without /proc. EPERM means it exists but is not ours. */
export function pidIsAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return error?.code === "EPERM"
  }
}

/**
 * A `/proc` start time is always a run of digits. A blank or whitespace string
 * is not "some start time": it can never match a live process, so validating it
 * as numeric keeps a malformed marker `unknown` (fail closed) instead of
 * letting it read as a dead owner.
 */
export function isNumericStartTime(value) {
  return typeof value === "string" && /^[0-9]+$/.test(value)
}

function processCommandLine(pid) {
  try {
    return readFileSync(`/proc/${pid}/cmdline`, "utf8")
  } catch {
    return null
  }
}

/**
 * Whether an argv0 is the compiled Auth server binary rather than the `go run`
 * wrapper. `go run` builds `.../exe/auth` and executes it: the server's argv0
 * basename is `auth`, the wrapper's is `go`.
 */
export function isAuthServerCommandLine(cmdline) {
  if (typeof cmdline !== "string" || cmdline === "") return false
  const argv0 = cmdline.split("\0")[0] ?? ""
  return basename(argv0) === "auth"
}

// A recorded pid alone proves nothing: Linux recycles pids. The triple check —
// the process exists, its start time still matches the recorded one, and its
// command line is the Auth binary — is what makes a recorded pid safe to signal.
// Returns null when all three match, otherwise the reason the marker is stale.
export function frozenAuthMismatch(pid, startTime) {
  if (!Number.isInteger(pid) || pid <= 0) return "the marker carries no usable pid"
  if (typeof startTime !== "string" || startTime === "") return "the marker carries no start time"
  const current = processStartTime(pid)
  if (current === null) return `pid ${pid} no longer exists`
  if (current !== startTime) {
    return `pid ${pid} was recycled (start time ${current}, recorded ${startTime})`
  }
  const cmdline = processCommandLine(pid)
  if (cmdline === null) return `pid ${pid} has no readable command line`
  if (!isAuthServerCommandLine(cmdline)) return `pid ${pid} is not the Auth binary`
  return null
}

/**
 * Whether the launcher that wrote the marker is still alive. A run that is still
 * executing owns its own freeze: another launcher must not SIGCONT an Auth that
 * run is deliberately holding stopped.
 *
 * A marker carrying a start time gets the strict check. A marker with
 * `launcherStartTime: null` was written on a host without /proc (macOS, the
 * BSDs, Windows); there the guarantee is pid-only and weaker, so pid liveness
 * decides and a recycled pid reads as the same launcher. Refusing on that false
 * positive is safe: the directory is simply not adopted.
 */
export function launcherStillRunning(marker) {
  if (!Number.isInteger(marker?.launcherPid) || marker.launcherPid <= 0) return false
  if (marker?.launcherStartTime === null) return pidIsAlive(marker.launcherPid)
  if (!isNumericStartTime(marker?.launcherStartTime)) return false
  return processStartTime(marker.launcherPid) === marker.launcherStartTime
}

// Resume an Auth this fixture (or a previous run) left in SIGSTOP. SIGSTOP is
// uncatchable, so a hard kill of the spec or the launcher can strand Auth
// stopped with its ports bound. A marker whose launcher is still alive belongs
// to a concurrent run and is left untouched; one that fails a check is never
// signalled. A stale marker is deleted so it cannot survive into the next start.
export function resumeFrozenAuth(markerPath) {
  if (!existsSync(markerPath)) return
  let marker
  try {
    marker = JSON.parse(readFileSync(markerPath, "utf8"))
  } catch {
    log(`auth: deleting an unreadable freeze marker at ${markerPath}; nothing signalled`)
    rmSync(markerPath, { force: true })
    return
  }
  if (launcherStillRunning(marker)) {
    log(
      `auth: freeze marker belongs to launcher pid ${marker.launcherPid}, which is still running; ` +
        "nothing signalled and the marker is left in place",
    )
    return
  }
  const reason = frozenAuthMismatch(marker?.pid, marker?.startTime)
  if (reason !== null) {
    log(`auth: freeze marker rejected (${reason}); nothing signalled`)
  } else {
    try {
      process.kill(marker.pid, "SIGCONT")
      log(`auth: resumed a previous run's frozen Auth pid ${marker.pid}`)
    } catch {
      log(`auth: previous run's frozen Auth pid ${marker.pid} went away before the resume`)
    }
  }
  rmSync(markerPath, { force: true })
}

// The fixture start path: resume whatever a previous run froze before this run
// starts its own Auth and binds the ports. `baseDir` is injectable for proofs.
export function resumeFrozenAuthOnStartup(baseDir = tmpdir()) {
  resumeFrozenAuth(authFreezeMarkerPath(baseDir))
}

// Delete the freeze marker on teardown so a normal exit never leaves one behind.
// Only the run whose state directory the marker records may remove it: a marker
// written by a concurrent run with a different state directory belongs to that
// run and is left for its own startup to resume. Unreadable content is junk and
// is removed.
export function discardFrozenAuthMarker(stateDirectory, baseDir = tmpdir()) {
  const markerPath = authFreezeMarkerPath(baseDir)
  if (!existsSync(markerPath)) return false
  let owner
  try {
    owner = JSON.parse(readFileSync(markerPath, "utf8"))?.stateDir
  } catch {
    owner = undefined
  }
  if (typeof owner === "string") {
    if (stateDirectory === undefined) return false
    if (resolve(owner) !== resolve(stateDirectory)) {
      log("auth: leaving a freeze marker owned by another run's state directory")
      return false
    }
  }
  rmSync(markerPath, { force: true })
  return true
}

/**
 * The marker this run owns, or null when absent/foreign. Unreadable content is
 * returned as an empty object so teardown can still delete the junk.
 */
export function readOwnedFreezeMarker(stateDirectory, baseDir = tmpdir()) {
  const markerPath = authFreezeMarkerPath(baseDir)
  if (!existsSync(markerPath)) return null
  let marker
  try {
    marker = JSON.parse(readFileSync(markerPath, "utf8"))
  } catch {
    return {}
  }
  if (typeof marker?.stateDir === "string") {
    if (stateDirectory === undefined) return null
    if (resolve(marker.stateDir) !== resolve(stateDirectory)) return null
  }
  return marker
}


// ---------------------------------------------------------------------------
// Redis owner marker
// ---------------------------------------------------------------------------

// Ownership rule: when this fixture cannot prove it owns a container or a
// marker, it refuses to act and reports why. It never deletes, stops, or claims
// a resource on a guess: a marker whose shape cannot be validated is `unknown`,
// and every caller treats `unknown` as fail-closed. A marker is claimed with an
// exclusive create so two live launchers cannot both believe they own it.

export const REDIS_OWNER_MARKER_NAME = "ibex-real-stack-redis-owner.json"
export const REDIS_OWNER_MARKER_ABSENT = "absent"
export const REDIS_OWNER_MARKER_VALID = "valid"
export const REDIS_OWNER_MARKER_UNKNOWN = "unknown"

/** The Redis owner marker's stable path. `baseDir` is injectable for tests. */
export function redisOwnerMarkerPath(baseDir = tmpdir()) {
  return join(baseDir, REDIS_OWNER_MARKER_NAME)
}

/**
 * Record the launcher that owns the fixture Redis container. Written before
 * `compose up -d redis`, so a concurrent or later run can prove who owns the
 * container before stopping or removing it. The pid alone is not proof: the
 * recorded `/proc` start time rejects a pid recycled by another process.
 * The create is exclusive (`wx`), so two live launchers cannot both claim the
 * same project. Written 0600.
 */
export function writeRedisOwnerMarker({ markerPath, stateDir, project, pid = process.pid }) {
  const launcherStartTime = processStartTime(pid)
  if (typeof launcherStartTime !== "string" || launcherStartTime === "") {
    throw new Error(
      `redis: cannot record an owner marker for pid ${pid}: its /proc start time is unavailable, ` +
        "so ownership cannot be proven",
    )
  }
  const marker = {
    project,
    stateDir,
    launcherPid: pid,
    launcherStartTime,
    at: new Date().toISOString(),
  }
  writeFileSync(markerPath, `${JSON.stringify(marker)}\n`, { mode: 0o600, flag: "wx" })
  chmodSync(markerPath, 0o600)
  return marker
}

/** The exact shape `redisOwnerStillRunning` can safely consume. */
export function isValidRedisOwnerMarker(marker) {
  return (
    marker !== null &&
    typeof marker === "object" &&
    !Array.isArray(marker) &&
    Number.isInteger(marker.launcherPid) &&
    marker.launcherPid > 0 &&
    isNumericStartTime(marker.launcherStartTime)
  )
}

/**
 * Read the Redis owner marker as a discriminated result:
 * `{ state: "absent" }`, `{ state: "valid", marker }`, or
 * `{ state: "unknown", path, reason }`. A truncated file, an array, or any
 * object without an integer `launcherPid` and a non-empty string
 * `launcherStartTime` is `unknown`; callers must fail closed and name the file
 * rather than treating it as an owner that is gone.
 */
export function readRedisOwnerMarker(markerPath) {
  if (!existsSync(markerPath)) {
    return { state: REDIS_OWNER_MARKER_ABSENT, path: markerPath }
  }
  let parsed
  try {
    parsed = JSON.parse(readFileSync(markerPath, "utf8"))
  } catch {
    return {
      state: REDIS_OWNER_MARKER_UNKNOWN,
      path: markerPath,
      reason: "the file is not readable JSON",
    }
  }
  if (!isValidRedisOwnerMarker(parsed)) {
    return {
      state: REDIS_OWNER_MARKER_UNKNOWN,
      path: markerPath,
      reason: "not an object with an integer launcherPid and a numeric launcherStartTime",
    }
  }
  return { state: REDIS_OWNER_MARKER_VALID, path: markerPath, marker: parsed }
}

/** Whether the marker's launcher is still alive, using the same pid + start time guard as Auth. */
export function redisOwnerStillRunning(marker) {
  return launcherStillRunning(marker)
}

/**
 * Remove the marker only when it still names this run's state directory and
 * launcher pid. An unreadable or invalid marker is `unknown` and is left in
 * place: deleting it on a guess would hide an owner that may still be alive.
 */
export function discardRedisOwnerMarker({ markerPath, stateDir, pid = process.pid }) {
  const markerState = readRedisOwnerMarker(markerPath)
  if (markerState.state === REDIS_OWNER_MARKER_ABSENT) return false
  if (markerState.state === REDIS_OWNER_MARKER_UNKNOWN) {
    log(`redis: leaving an unreadable owner marker at ${markerPath}; nothing removed`)
    return false
  }
  const marker = markerState.marker
  if (typeof marker.stateDir === "string" && resolve(marker.stateDir) !== resolve(stateDir)) {
    return false
  }
  if (marker.launcherPid !== pid) return false
  rmSync(markerPath, { force: true })
  return true
}

/** True once `pid` is gone or a different process has taken the pid. */
export async function waitForProcessGone(pid, startTime, timeoutMs = 5_000) {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const current = processStartTime(pid)
    if (current === null || current !== startTime) return true
    if (Date.now() >= deadline) return false
    await sleep(50)
  }
}

/**
 * Before `stopChildren`: if this run's marker names a live Auth, SIGCONT it so
 * the SIGTERM that follows can actually be delivered to a process that is not
 * stopped. Returns the recorded pid/start time, or null when nothing matched.
 */
export function resumeFrozenAuthForShutdown(stateDirectory, baseDir = tmpdir()) {
  const frozen = readOwnedFreezeMarker(stateDirectory, baseDir)
  if (!frozen) return null
  // A marker can name this state directory while belonging to another, still
  // running launcher (a reused --state-dir). Resuming that Auth would break the
  // other run's deliberate freeze, so leave it alone.
  if (
    Number.isInteger(frozen.launcherPid) &&
    frozen.launcherPid !== process.pid &&
    launcherStillRunning(frozen)
  ) {
    log(
      `teardown: freeze marker belongs to launcher pid ${frozen.launcherPid}, which is still running; ` +
        "nothing signalled",
    )
    return null
  }
  if (frozenAuthMismatch(frozen.pid, frozen.startTime) !== null) return null
  try {
    process.kill(frozen.pid, "SIGCONT")
    log(`teardown: resumed the frozen Auth pid ${frozen.pid} before stopping children`)
  } catch {
    log(`teardown: frozen Auth pid ${frozen.pid} went away before the resume`)
  }
  return { pid: frozen.pid, startTime: frozen.startTime }
}

/**
 * After `stopChildren`: the marker is deleted only once the recorded Auth pid is
 * gone. If it is still alive, the marker is left for the next start to resume
 * rather than stranding a stopped Auth with its ports bound.
 */
export async function clearFrozenAuthAfterStop(
  frozen,
  stateDirectory,
  baseDir = tmpdir(),
  timeoutMs = 5_000,
) {
  if (frozen) {
    const gone = await waitForProcessGone(frozen.pid, frozen.startTime, timeoutMs)
    if (!gone) {
      log(
        `teardown: leaving the freeze marker; Auth pid ${frozen.pid} has not stopped, ` +
          "so the next start must resume it",
      )
      return false
    }
  }
  const removed = discardFrozenAuthMarker(stateDirectory, baseDir)
  if (removed) log("teardown: removed the freeze marker after Auth stopped")
  return removed
}

// ---------------------------------------------------------------------------
// Nondev key, leaf and token material
// ---------------------------------------------------------------------------

// Generate an RSA 2048 private key (0600) and, when asked, the public key as a
// 0644 file the API can load through DASHBOARD_JWT_PUBLIC_KEYS_FILE.
export function generateRsaKeyPair({ run, opensslPath, privateFile, publicFile }) {
  run(
    opensslPath,
    ["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", privateFile],
    { label: "openssl genpkey" },
  )
  chmodSync(privateFile, 0o600)
  if (!publicFile) return
  const publicPem = run(opensslPath, ["pkey", "-in", privateFile, "-pubout"], {
    label: "openssl pkey",
  })
  writeFileSync(publicFile, publicPem, { mode: 0o644 })
  chmodSync(publicFile, 0o644)
}

// Sign a dedicated gRPC leaf with the fixture's one-day CA. A CA:TRUE leaf is
// rejected by some TLS clients, so the CA only signs; it never serves. The leaf
// carries an IP SAN because modern clients reject a CN-only certificate.
export function generateGrpcLeaf({
  run,
  opensslPath,
  stateDir,
  tlsCert,
  tlsKey,
  certFile,
  keyFile,
}) {
  const csr = join(stateDir, "grpc-server.csr")
  const extensions = join(stateDir, "grpc-server.ext")
  run(
    opensslPath,
    ["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", keyFile],
    { label: "openssl genpkey (grpc leaf)" },
  )
  chmodSync(keyFile, 0o600)
  run(opensslPath, ["req", "-new", "-key", keyFile, "-subj", "/CN=127.0.0.1", "-out", csr], {
    label: "openssl req (grpc leaf)",
  })
  writeFileSync(
    extensions,
    [
      "basicConstraints=critical,CA:FALSE",
      "keyUsage=critical,digitalSignature,keyEncipherment",
      "extendedKeyUsage=serverAuth",
      "subjectAltName=IP:127.0.0.1,DNS:localhost",
      "",
    ].join("\n"),
    { mode: 0o600 },
  )
  run(
    opensslPath,
    [
      "x509",
      "-req",
      "-in",
      csr,
      "-CA",
      tlsCert,
      "-CAkey",
      tlsKey,
      "-CAcreateserial",
      "-days",
      "1",
      "-extfile",
      extensions,
      "-out",
      certFile,
    ],
    { label: "openssl x509 (grpc leaf)" },
  )
  chmodSync(certFile, 0o644)
  rmSync(csr, { force: true })
  rmSync(extensions, { force: true })
}

/**
 * Generate the per-run nondev material. Secrets live only in the caller's
 * process and the spawn env; the keys live in 0600 files. Nothing here is
 * written to state.json.
 */
export function generateNonDevMaterial({ run, opensslPath, stateDir, files }) {
  const dashboardCsrfSecret = randomBytes(32).toString("hex")
  const operatorCursorSecret = randomBytes(32).toString("hex")
  // Standard base64 of exactly 32 random bytes: AuthService's sealed TOTP
  // secret KEK. It stays in the Auth child's environment and is never written
  // to state.json, a log line, or evidence.
  const credentialsMasterKey = randomBytes(32).toString("base64")
  generateRsaKeyPair({
    run,
    opensslPath,
    privateFile: files.sessionPrivateKeyFile,
    publicFile: files.sessionPublicKeyFile,
  })
  generateRsaKeyPair({
    run,
    opensslPath,
    privateFile: files.policySigningKeyFile,
    publicFile: null,
  })
  generateGrpcLeaf({
    run,
    opensslPath,
    stateDir,
    tlsCert: files.tlsCert,
    tlsKey: files.tlsKey,
    certFile: files.grpcCertFile,
    keyFile: files.grpcKeyFile,
  })
  return {
    dashboardCsrfSecret,
    operatorCursorSecret,
    credentialsMasterKey,
  }
}

/**
 * Mint a distinct AuthService credential pair per tenant (ADR-0103). Each
 * tenant gets 32 random bytes as hex for its issue and lifecycle purposes; no
 * value is shared across tenants or purposes, because AuthService's unique
 * digest constraint refuses a credential bound to two organizations or two
 * purposes.
 */
export function generateTenantAuthCredentials(tenants) {
  if (!Array.isArray(tenants)) {
    throw new Error("generateTenantAuthCredentials requires an array of tenants")
  }
  const used = new Set()
  const mint = () => {
    let value = randomBytes(32).toString("hex")
    while (used.has(value)) value = randomBytes(32).toString("hex")
    used.add(value)
    return value
  }
  const credentials = {}
  for (const tenant of tenants) {
    if (typeof tenant?.key !== "string" || tenant.key === "") {
      throw new Error("each tenant must carry a non-empty key for Auth service credentials")
    }
    if (Object.hasOwn(credentials, tenant.key)) {
      throw new Error(`duplicate tenant key ${tenant.key} for Auth service credentials`)
    }
    credentials[tenant.key] = {
      issueToken: mint(),
      lifecycleToken: mint(),
    }
  }
  return credentials
}

/**
 * Write one 0600 `lifecycle.<tenantKey>.token` file per tenant for the
 * real-auth-session org-fence probe. Each tenant's lifecycle credential stays
 * out of state.json and the launcher log.
 */
export function writeTenantLifecycleTokenFiles(stateDir, tenants, credentialsByKey) {
  if (!Array.isArray(tenants)) {
    throw new Error("writeTenantLifecycleTokenFiles requires an array of tenants")
  }
  for (const tenant of tenants) {
    const key = typeof tenant?.key === "string" ? tenant.key : ""
    if (!/^[a-z0-9_-]+$/.test(key)) {
      throw new Error("each tenant must carry a safe key for its lifecycle token file")
    }
    const token = credentialsByKey?.[key]?.lifecycleToken
    if (typeof token !== "string" || token.trim() === "") {
      throw new Error(`tenant ${key} has no lifecycle token to write`)
    }
    const lifecycleFile = join(stateDir, `lifecycle.${key}.token`)
    writeFileSync(lifecycleFile, `${token.trim()}\n`, { mode: 0o600 })
    chmodSync(lifecycleFile, 0o600)
  }
}

/**
 * Render the per-org API credential map for `IBEX_API_AUTH_CREDENTIALS`.
 * Validates the org id and pair shape without ever echoing a token value in an
 * error: the API refuses duplicate orgs or credential values at startup.
 */
export function apiAuthCredentialsJson(tenants, credentialsByKey) {
  if (!Array.isArray(tenants)) {
    throw new Error("apiAuthCredentialsJson requires an array of tenants")
  }
  if (
    credentialsByKey === null ||
    typeof credentialsByKey !== "object" ||
    Array.isArray(credentialsByKey)
  ) {
    throw new Error("apiAuthCredentialsJson requires credentials keyed by tenant")
  }
  const seenOrgs = new Set()
  const seenTokens = new Set()
  const entries = []
  for (const tenant of tenants) {
    if (typeof tenant?.key !== "string" || tenant.key === "") {
      throw new Error("each tenant must carry a non-empty key for the API auth credential map")
    }
    if (typeof tenant.orgId !== "string" || tenant.orgId.trim() === "") {
      throw new Error(`tenant ${tenant.key} has no org_id for the API auth credential map`)
    }
    const orgId = tenant.orgId.trim()
    if (seenOrgs.has(orgId)) {
      throw new Error(`tenant ${tenant.key} repeats an org_id in the API auth credential map`)
    }
    seenOrgs.add(orgId)
    const pair = credentialsByKey[tenant.key]
    if (pair === null || typeof pair !== "object" || Array.isArray(pair)) {
      throw new Error(`tenant ${tenant.key} has no Auth service credential pair`)
    }
    const lifecycle = typeof pair.lifecycleToken === "string" ? pair.lifecycleToken.trim() : ""
    const issue = typeof pair.issueToken === "string" ? pair.issueToken.trim() : ""
    if (lifecycle === "" || issue === "") {
      throw new Error(
        `tenant ${tenant.key} Auth service credential pair must carry both lifecycle and issue tokens`,
      )
    }
    if (lifecycle === issue) {
      throw new Error(`tenant ${tenant.key} Auth service lifecycle and issue tokens must differ`)
    }
    for (const [label, value] of [
      ["lifecycle", lifecycle],
      ["issue", issue],
    ]) {
      if (seenTokens.has(value)) {
        throw new Error(
          `tenant ${tenant.key} ${label} Auth service token is not distinct across organizations and purposes`,
        )
      }
      seenTokens.add(value)
    }
    entries.push({ org_id: orgId, lifecycle_token: lifecycle, issue_token: issue })
  }
  return JSON.stringify(entries)
}

// ---------------------------------------------------------------------------
// Nondev Auth and API environments
// ---------------------------------------------------------------------------

/** The staging AuthService environment for the Auth-owned session path. */
export function buildNonDevAuthEnv({
  environ,
  authDsn,
  authPort,
  authGrpcPort,
  redisUrl,
  sessionPrivateKeyFile,
  policySigningKeyFile,
  grpcCertFile,
  grpcKeyFile,
  credentialsMasterKey,
}) {
  const env = {
    ...environ,
    IBEX_ENV: NONDEV_ENVIRONMENT,
    IBEX_LOG_LEVEL: "INFO",
    POSTGRES_DSN: authDsn,
    IBEX_PORT: String(authPort),
    IBEX_GRPC_PORT: String(authGrpcPort),
    REDIS_URL: redisUrl,
    JWT_PRIVATE_KEY_PEM: "",
    JWT_PRIVATE_KEY_FILE: sessionPrivateKeyFile,
    IBEX_AUTH_POLICY_SIGNING_KEY_PEM: "",
    IBEX_AUTH_POLICY_SIGNING_KEY_FILE: policySigningKeyFile,
    IBEX_AUTH_GRPC_TLS_CERT_FILE: grpcCertFile,
    IBEX_AUTH_GRPC_TLS_KEY_FILE: grpcKeyFile,
    IBEX_AUTH_TOTP_ENABLED: "true",
    IBEX_CREDENTIALS_MASTER_KEY: credentialsMasterKey,
    IBEX_CREDENTIALS_MASTER_KEY_ID: "v1",
    OTEL_EXPORTER_OTLP_ENDPOINT: "",
  }
  // AuthService holds only credential digests; the per-org plaintext lives in
  // bootstrap and the API map. Never inherit an ambient static token pair.
  delete env.IBEX_AUTH_ISSUE_TOKEN
  delete env.IBEX_AUTH_LIFECYCLE_TOKEN
  return env
}

/** The staging API environment for the Auth-owned session path. */
export function buildNonDevApiEnv({
  environ,
  runtimeDatabaseUrl,
  authGrpcPort,
  tlsCert,
  authCredentialsJson,
  operatorCursorSecret,
  dashboardCsrfSecret,
  sessionPublicKeyFile,
  baseUrl,
  redisUrl,
}) {
  if (typeof authCredentialsJson !== "string" || authCredentialsJson.trim() === "") {
    throw new Error("nondev API requires the per-org IBEX_API_AUTH_CREDENTIALS JSON map")
  }
  const env = {
    ...environ,
    IBEX_ENV: NONDEV_ENVIRONMENT,
    IBEX_API_DATABASE_URL: runtimeDatabaseUrl,
    IBEX_AUTH_GRPC_ADDR: `127.0.0.1:${authGrpcPort}`,
    IBEX_AUTH_GRPC_CA_FILE: tlsCert,
    // 2000 ms bounds the Auth gRPC call, including the Argon2id PAT validation
    // on login, and stays below the BFF's five-second fetch timeout, so a
    // frozen or loaded AuthService surfaces as a 503 from the API instead of
    // racing the relay and becoming a transport error. This matches the v1
    // compose profile; the development profile uses 5000.
    IBEX_API_AUTH_TIMEOUT_MS: "2000",
    IBEX_API_AUTH_CREDENTIALS: authCredentialsJson,
    IBEX_OPERATOR_CURSOR_SECRET: operatorCursorSecret,
    DASHBOARD_CSRF_SECRET: dashboardCsrfSecret,
    DASHBOARD_COOKIE_SECURE: "true",
    DASHBOARD_JWT_PUBLIC_KEYS_FILE: sessionPublicKeyFile,
    IBEX_OPERATOR_FEATURE_ENABLED: "true",
    IBEX_ALLOWED_ORIGINS: baseUrl,
    REDIS_URL: redisUrl,
    IBEX_API_REDIS_URL: redisUrl,
    PYTHONUNBUFFERED: "1",
  }
  // The nondev profile must not carry the development HMAC escape hatch or an
  // ambient inline public key that would shadow the generated file, and the API
  // child reaches the database only through the least-privilege ibex_runtime
  // login in IBEX_API_DATABASE_URL. Drop every launcher-only variable.
  delete env.IBEX_REAL_DSN
  delete env.POSTGRES_DSN
  delete env.JWT_HMAC_SECRET
  delete env.IBEX_API_JWT_HMAC_SECRET
  delete env.DASHBOARD_JWT_PUBLIC_KEYS_PEM
  delete env.IBEX_API_JWT_PUBLIC_KEYS_PEM
  // TOTP enrollment/sealing belongs to AuthService only. The API child neither
  // reads this KEK nor publishes it to any request path.
  delete env.IBEX_CREDENTIALS_MASTER_KEY
  delete env.IBEX_CREDENTIALS_MASTER_KEY_ID
  delete env.IBEX_AUTH_TOTP_ENABLED
  // The per-org map is the only AuthService credential source for the API.
  delete env.IBEX_AUTH_ISSUE_TOKEN
  delete env.IBEX_AUTH_LIFECYCLE_TOKEN
  return env
}

// ---------------------------------------------------------------------------
// Auth server pid
// ---------------------------------------------------------------------------

// Resolve the pid that owns a listening TCP port. The SIGSTOP proof must signal
// the process that actually serves the socket, not a parent runner. `ss` is
// preferred; `lsof` is the fallback.
function findListenerPid(port) {
  if (commandExists("ss")) {
    const result = spawnSync("ss", ["-ltnpH", `sport = :${port}`], { encoding: "utf8" })
    const match = /pid=(\d+)/.exec(result.stdout ?? "")
    if (result.status === 0 && match) return Number(match[1])
  }
  if (commandExists("lsof")) {
    const result = spawnSync("lsof", ["-tiTCP:" + port, "-sTCP:LISTEN"], { encoding: "utf8" })
    const first = (result.stdout ?? "").trim().split(/\s+/).filter(Boolean)[0]
    if (result.status === 0 && first) return Number(first)
  }
  return null
}

// `go run` builds the auth binary and executes it as a child. The SIGSTOP proof
// needs the server's own pid, because SIGSTOP is uncatchable and cannot be
// forwarded from the `go run` parent. Read /proc first and fall back to pgrep;
// if neither finds a child, the parent itself is the runner.
async function findDescendantPid(parentPid, timeoutMs = 15_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const children = readFileSync(`/proc/${parentPid}/task/${parentPid}/children`, "utf8")
        .trim()
        .split(/\s+/)
        .filter(Boolean)
      if (children.length > 0) return Number(children[0])
    } catch {
      const pgrep = spawnSync("pgrep", ["-P", String(parentPid)], { encoding: "utf8" })
      const first = (pgrep.stdout ?? "").trim().split(/\s+/).filter(Boolean)[0]
      if (first) return Number(first)
    }
    await sleep(100)
  }
  return parentPid
}

/**
 * The pid the SIGSTOP proof may freeze, verified to be the compiled Auth server.
 * A `go run` wrapper is not signalable with the intended effect and would leave
 * the real server running, so a mismatch fails the run instead of freezing the
 * wrong process.
 */
export async function resolveAuthServerPid({ port, parentPid }) {
  const pid = findListenerPid(port) ?? (await findDescendantPid(parentPid))
  const cmdline = processCommandLine(pid)
  if (!isAuthServerCommandLine(cmdline)) {
    const argv0 = typeof cmdline === "string" ? (cmdline.split("\0")[0] ?? "<empty>") : "<unreadable>"
    throw new Error(
      `auth: refusing to freeze pid ${pid}: its command line is not the compiled Auth server ` +
        `binary (argv0 ${argv0}); a go run wrapper would be the wrong process`,
    )
  }
  return pid
}
