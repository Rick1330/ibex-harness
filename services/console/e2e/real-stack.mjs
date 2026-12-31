#!/usr/bin/env node
/**
 * Reduced but real two-organisation stack for the Console browser journey.
 *
 * Real and running: PostgreSQL (the repository's compose test database),
 * AuthService (Go, HTTP + gRPC), the Python management API (uvicorn with TLS),
 * the Nuxt Console with its same-origin Nitro BFF, and the browser Playwright
 * drives. Skipped: TEI/embeddings, the memory service, workers, ClickHouse.
 * Operator reads do not touch any of them. AuthService validates every PAT; in
 * IBEX_ENV=development the API mints its provisional HMAC session after that
 * validation, and staging/production use the Auth-owned session path. P2-07
 * stays open: this is two real provisioned organisations behind the real stack,
 * but a reduced one.
 *
 * Writes only inside a fixture-owned state directory: it creates a mkdtemp
 * directory when none is supplied, and otherwise claims a supplied directory
 * only when it carries the `created-by-real-stack` marker. A pre-existing
 * user-supplied directory without that marker is never removed, so a
 * `--state-dir` pointing at real work cannot be deleted. Prints only non-secret
 * readiness lines and stops every child process it started on exit, on SIGINT,
 * and on SIGTERM. The test database is started as the single `postgres` compose
 * service in the compose file's default project (so it stays `test-postgres-1`)
 * and stopped only when this process started it, so the volume and its argon2id
 * hashes survive. The development profile never touches Redis or ClickHouse. The
 * PATs live only in the 0600 files the bootstrap command writes; they are never
 * read into a log line here.
 *
 * `IBEX_REAL_PROFILE=nondev` switches the same fixture to the Auth-owned session
 * profile: staging AuthService and API, RS256 session issuance over TLS gRPC to
 * AuthService, TOTP step-up enabled with both owner accounts enrolled through
 * the internal `totp-enroll` CLI before the API starts, and a real Redis. The
 * default `development` profile is unchanged.
 *
 * Prerequisites: `pnpm install` at the repository root (the Console needs its
 * node_modules), `go`, `buf`, `uv`, `openssl`, and either Podman + Compose or a
 * reachable PostgreSQL named by IBEX_REAL_DSN (an owner-capable DSN).
 *
 * The `nondev` profile has an additional prerequisite: it starts its own Redis,
 * so a working Compose runtime is required even when IBEX_REAL_DSN supplies
 * PostgreSQL. A reachable PostgreSQL alone is not enough for `nondev`.
 */

import { spawn, spawnSync } from "node:child_process"
import { randomBytes, randomUUID } from "node:crypto"
import {
  chmodSync,
  closeSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs"
import { request as httpRequest } from "node:http"
import { request as httpsRequest } from "node:https"
import { connect } from "node:net"
import { tmpdir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"

import {
  AUTH_FREEZE_MARKER_NAME,
  COMPOSE_PROJECT,
  authFreezeMarkerPath,
  buildNonDevApiEnv,
  buildNonDevAuthEnv,
  clearFrozenAuthAfterStop,
  commandExists,
  composeEnvironment,
  discardFrozenAuthMarker,
  discardRedisOwnerMarker,
  frozenAuthMismatch,
  generateNonDevMaterial,
  generateTenantAuthCredentials,
  apiAuthCredentialsJson as buildApiAuthCredentialsJson,
  isAuthServerCommandLine,
  pidIsAlive,
  processIdentity,
  processStartTime,
  procStartTimeAvailable,
  readOwnedFreezeMarker,
  readRedisOwnerMarker,
  redisOwnerMarkerPath,
  redisOwnerStillRunning,
  resolveAuthServerPid,
  resolveRedisPort,
  resumeFrozenAuth,
  resumeFrozenAuthForShutdown,
  resumeFrozenAuthOnStartup,
  sleep,
  waitForProcessGone,
  writeRedisOwnerMarker,
  writeTenantLifecycleTokenFiles,
} from "./real-stack-nondev.mjs"
import {
  assertRedisLoopback,
  composeServiceIsAlreadyRunning,
  lookupComposeServiceContainer,
  resolveComposeInvocation,
  startComposeService,
  startFixtureRedis,
  stopAndRemoveComposeService,
  stopComposeService,
  writeRedisLoopbackOverride,
} from "./real-stack-compose.mjs"
import { stopChildRecords } from "./real-stack-process.mjs"
import {
  claimLauncherMarker,
  discardLauncherMarker,
  stateFilePath,
  writeState,
} from "./real-stack-state.mjs"
import { bootstrapTenant, buildTenants, seedTenants } from "./real-stack-tenants.mjs"
import { enrollTotpForTenants } from "./real-stack-totp.mjs"

// Re-exported so the unit test and the freeze proofs keep one import surface.
export {
  AUTH_FREEZE_MARKER_NAME,
  authFreezeMarkerPath,
  clearFrozenAuthAfterStop,
  composeEnvironment,
  composeServiceIsAlreadyRunning,
  discardFrozenAuthMarker,
  discardRedisOwnerMarker,
  frozenAuthMismatch,
  isAuthServerCommandLine,
  lookupComposeServiceContainer,
  pidIsAlive,
  processIdentity,
  processStartTime,
  procStartTimeAvailable,
  readOwnedFreezeMarker,
  readRedisOwnerMarker,
  redisOwnerMarkerPath,
  redisOwnerStillRunning,
  resolveRedisPort,
  resumeFrozenAuth,
  resumeFrozenAuthForShutdown,
  resumeFrozenAuthOnStartup,
  stopChildRecords,
  waitForProcessGone,
  writeRedisOwnerMarker,
}

const here = dirname(fileURLToPath(import.meta.url))
const consoleDir = resolve(here, "..")
const repoRoot = resolve(consoleDir, "..", "..")
const apiDir = join(repoRoot, "services", "api")
const seedHelper = join(here, "real-seed.py")
const testComposeFile = join(repoRoot, "infra", "compose", "test", "docker-compose.yml")
const testComposeEnv = join(repoRoot, "infra", "compose", "test", ".env.example")

const CONSOLE_PORT = 3284
const API_PORT = 8010
const AUTH_PORT = 8081
const AUTH_GRPC_PORT = 9091
const BASE_URL = `https://127.0.0.1:${CONSOLE_PORT}`
const API_URL = `https://127.0.0.1:${API_PORT}`
// Resolved only when the nondev profile starts Redis. A development run with a
// reachable PostgreSQL must not validate REDIS_PORT it never uses.
let redisPort = null

const RUNTIME_LOGIN_PASSWORD = "capability-test-only-runtime"
const AUTH_LOGIN_PASSWORD = "capability-test-only-auth"
const BOOTSTRAP_LOGIN_PASSWORD = "capability-test-only-bootstrap"
const WORKER_LOGIN_PASSWORD = "capability-test-only-worker"

// The marker the Playwright config writes into the state directory it creates,
// and that this launcher writes into one it creates itself. Its presence is the
// only proof that a directory belongs to this fixture and may be removed.
export const STATE_DIR_MARKER = "created-by-real-stack"

let stateDir
let tlsKey
let tlsCert
let stateFile
let ownsStateDir = false
// Minted once per launcher invocation. Evidence is scoped to this id rather than
// to the state-directory name, so a new run that reuses a state directory gets a
// new id (dropping the previous run's scenarios) while a Playwright worker
// restart in the same run resolves the same id (keeping its scenarios).
const runId = randomUUID()

const children = []
// One invocation per service: Redis pins the fixture-owned project, PostgreSQL
// keeps the compose file's default project so `test-postgres-1` is unchanged.
let startedRedisCompose = null
let startedDatabaseCompose = null
let startedDatabase = false
let closing = false
// Set at the very start of shutdown, before any child is swept. Every child
// spawn checks it so a retry that resumes during teardown cannot start a
// process after stopChildren() has already finished.
let shuttingDown = false
let keepAlive
// IBEX_REAL_PROFILE selects the session profile. `development` keeps the
// historical HMAC-provisional stack; `nondev` boots the Auth-owned RS256 path.
let profile = "development"
let apiAuthCredentialsJson = ""
let credentialsMasterKey = ""
let dashboardCsrfSecret = ""
let operatorCursorSecret = ""
let redisUrl = ""
let startedRedis = false
let authServerPid = null
let sessionPrivateKeyFile
let sessionPublicKeyFile
let policySigningKeyFile
let grpcCertFile
let grpcKeyFile

function log(message) {
  console.log(`[real-stack] ${message}`)
}

export function redact(value) {
  return String(value)
    .replace(
      /postgres(?:ql)?(?:\+asyncpg)?:\/\/[^@\s'"`]+@/gi,
      "postgres://<redacted>@",
    )
    .replace(/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/g, "<redacted JWT>")
    .replace(/ibex_pat_[A-Za-z0-9_-]+/g, "<redacted PAT>")
    .replace(/\b[0-9a-f]{64}\b/gi, "<redacted hex64>")
}

function fail(message) {
  const error = new Error(message)
  error.expected = true
  throw error
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    env: options.env ?? process.env,
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
    timeout: options.timeout ?? 600_000,
  })
  if (result.error) fail(`${options.label ?? command}: ${result.error.message}`)
  if (result.status !== 0) {
    const tail = redact(`${result.stdout ?? ""}\n${result.stderr ?? ""}`).trim().slice(-4000)
    fail(`${options.label ?? command} exited ${result.status}\n${tail}`)
  }
  return result.stdout ?? ""
}

function writeStateMarker(directory) {
  writeFileSync(join(directory, STATE_DIR_MARKER), `${STATE_DIR_MARKER}\n`, { mode: 0o600 })
}

// Ownership rule: remove a state directory only when this fixture created it.
// No directory supplied: create a mkdtemp directory and mark it. Supplied but
// absent: create it and mark it. Supplied and already present: adopt it only
// when it carries our marker (the config marks the temp directory it creates);
// a pre-existing directory without the marker belongs to the caller and is
// never removed. `baseDir` is injectable so the unit test does not touch the
// real tmp root.
export function claimStateDir(suppliedDir, baseDir = tmpdir()) {
  if (!suppliedDir) {
    const directory = mkdtempSync(join(baseDir, "ibex-real-stack-"))
    writeStateMarker(directory)
    return { dir: directory, owned: true }
  }
  const directory = resolve(suppliedDir)
  if (!existsSync(directory)) {
    mkdirSync(directory, { recursive: true, mode: 0o700 })
    writeStateMarker(directory)
    return { dir: directory, owned: true }
  }
  const marker = join(directory, STATE_DIR_MARKER)
  const owned = existsSync(marker) && readFileSync(marker, "utf8").trim() === STATE_DIR_MARKER
  return { dir: directory, owned }
}

function prepareStateDir() {
  const stateArgIndex = process.argv.indexOf("--state-dir")
  const supplied =
    (stateArgIndex >= 0 ? process.argv[stateArgIndex + 1] : undefined) ??
    process.env.IBEX_REAL_STATE_DIR?.trim()
  const claimed = claimStateDir(supplied)
  stateDir = claimed.dir
  ownsStateDir = claimed.owned
  if (ownsStateDir) chmodSync(stateDir, 0o700)
  tlsKey = join(stateDir, "server.key")
  tlsCert = join(stateDir, "server.crt")
  stateFile = stateFilePath(stateDir)
  sessionPrivateKeyFile = join(stateDir, "session-signing.key")
  sessionPublicKeyFile = join(stateDir, "session-signing.pub")
  policySigningKeyFile = join(stateDir, "policy-signing.key")
  grpcCertFile = join(stateDir, "grpc-server.crt")
  grpcKeyFile = join(stateDir, "grpc-server.key")
}

function stripDriver(dsn) {
  return dsn
    .replace(/^postgresql\+asyncpg:/i, "postgres:")
    .replace(/^postgres\+asyncpg:/i, "postgres:")
}

function withLogin(dsn, login, password) {
  const url = new URL(stripDriver(dsn))
  url.username = login
  url.password = password
  return url.toString()
}

function asyncDsn(dsn) {
  const url = new URL(stripDriver(dsn))
  url.protocol = "postgresql+asyncpg:"
  return url.toString()
}

// `new URL(dsn).hostname` returns an IPv6 literal wrapped in brackets (`[::1]`),
// which `net.connect` cannot resolve. Strip the brackets before the TCP probe.
export function parseDsnHost(dsn) {
  const url = new URL(stripDriver(dsn))
  return {
    host: url.hostname.replace(/^\[|\]$/g, ""),
    port: Number(url.port || 5432),
  }
}

function probe(url, caFile) {
  return new Promise((resolvePromise) => {
    const isHttps = url.startsWith("https:")
    const client = isHttps ? httpsRequest : httpRequest
    const options = { timeout: 2500 }
    if (isHttps) {
      options.ca = readFileSync(caFile)
      options.rejectUnauthorized = true
    }
    const req = client(
      url,
      options,
      (response) => {
        response.resume()
        resolvePromise(response.statusCode ?? 0)
      },
    )
    req.on("error", () => resolvePromise(0))
    req.on("timeout", () => {
      req.destroy()
      resolvePromise(0)
    })
    req.end()
  })
}

async function waitForUrl(label, url, options = {}) {
  const deadline = Date.now() + (options.timeoutMs ?? 120_000)
  const accept = options.accept ?? ((status) => status === 200)
  let last = 0
  while (Date.now() < deadline) {
    last = await probe(url, options.caFile)
    if (accept(last)) {
      log(`${label}: ready (${url.replace(/\/\/[^/]+/, "//127.0.0.1")})`)
      return
    }
    await sleep(300)
  }
  fail(`${label}: not ready at ${url} (last status ${last || "no response"})`)
}

function portIsListening(host, port, timeoutMs = 1500) {
  return new Promise((resolvePromise) => {
    const socket = connect({ host, port })
    const done = (value) => {
      socket.destroy()
      resolvePromise(value)
    }
    socket.setTimeout(timeoutMs)
    socket.once("connect", () => done(true))
    socket.once("error", () => done(false))
    socket.once("timeout", () => done(false))
  })
}

async function waitForTcp(label, host, port, timeoutMs = 120_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (await portIsListening(host, port)) {
      log(`${label}: accepting connections on ${host}:${port}`)
      return
    }
    await sleep(500)
  }
  fail(`${label}: nothing listening on ${host}:${port}`)
}

function ownerDsnFromEnvironment() {
  const raw = process.env.IBEX_REAL_DSN?.trim()
  if (!raw) return null
  return stripDriver(raw)
}

function resolveCompose(project, extraComposeFiles = []) {
  return resolveComposeInvocation({
    environ: process.env,
    fail,
    composeFile: testComposeFile,
    composeEnvFile: testComposeEnv,
    project,
    extraComposeFiles,
  })
}

// Start the test PostgreSQL service in the compose file's default project and
// record whether this run owns it. No project is passed, so the container stays
// `test-postgres-1` for the `infra/scripts/*` psql fallbacks. A container that
// was already running is left to its owner.
function startTestPostgres() {
  const compose = resolveCompose()
  const alreadyRunning = startComposeService({
    compose,
    service: "postgres",
    run,
    cwd: repoRoot,
    env: composeEnvironment(),
    label: "compose up -d postgres",
    timeout: 600_000,
    log,
  })
  startedDatabaseCompose = compose
  startedDatabase = !alreadyRunning
}

async function resolveOwnerDsn() {
  const provided = ownerDsnFromEnvironment()
  if (provided) {
    log("postgres: using IBEX_REAL_DSN")
    return provided
  }
  // Never stop a database this process did not start. If something already
  // listens on the compose port, use it and leave its lifecycle alone.
  if (await portIsListening("127.0.0.1", 5433)) {
    log("postgres: 127.0.0.1:5433 is already listening; leaving its lifecycle untouched")
    return "postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable"
  }
  log("postgres: starting only the test PostgreSQL service (compose up -d postgres)")
  if (commandExists("systemctl")) {
    spawnSync("systemctl", ["--user", "start", "podman.socket"], { encoding: "utf8" })
  }
  startTestPostgres()
  return "postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable"
}

function generateTls() {
  run(
    process.env.OPENSSL_BIN || "openssl",
    [
      "req",
      "-x509",
      "-newkey",
      "rsa:2048",
      "-nodes",
      "-days",
      "1",
      "-keyout",
      tlsKey,
      "-out",
      tlsCert,
      "-subj",
      "/CN=127.0.0.1",
      "-addext",
      "subjectAltName=IP:127.0.0.1,DNS:localhost",
      "-addext",
      "basicConstraints=critical,CA:TRUE",
    ],
    { label: "openssl" },
  )
  chmodSync(tlsKey, 0o600)
  log("tls: generated a one-day CA:TRUE certificate for 127.0.0.1/localhost")
}

// Resolve IBEX_REAL_PROFILE. Only the two documented profiles are accepted, so a
// typo cannot silently fall back to the development HMAC path.
function resolveProfile() {
  const raw = (process.env.IBEX_REAL_PROFILE ?? "development").trim().toLowerCase()
  if (raw !== "development" && raw !== "nondev") {
    fail(`IBEX_REAL_PROFILE must be development or nondev, got ${raw || "empty"}`)
  }
  return raw
}

function nonDevRedisPort() {
  if (redisPort === null) redisPort = resolveRedisPort()
  return redisPort
}

// Start the repository's own Redis on the resolved port, in the fixture project.
// The Compose helper removes this project's own leftover container (a hard kill
// leaves one detached) only when its launcher marker proves the owner is gone;
// a foreign listener still fails.
async function startTestRedis() {
  const port = nonDevRedisPort()
  redisUrl = `redis://127.0.0.1:${port}/0`
  const overrideFile = writeRedisLoopbackOverride(stateDir)
  const compose = resolveCompose(COMPOSE_PROJECT, [overrideFile])
  const started = await startFixtureRedis({
    compose,
    redisPort: port,
    cwd: repoRoot,
    env: composeEnvironment(process.env, port),
    run,
    log,
    fail,
    portIsListening,
    isShuttingDown: () => shuttingDown,
    owner: {
      markerPath: redisOwnerMarkerPath(),
      stateDirectory: stateDir,
      launcherPid: process.pid,
      project: COMPOSE_PROJECT,
    },
  })
  if (!started) return
  startedRedisCompose = compose
  startedRedis = true
  log(`redis: this run started the session store on 127.0.0.1:${port}`)
  await waitForTcp("redis", "127.0.0.1", port, 120_000)
  assertRedisLoopback({
    compose,
    port,
    cwd: repoRoot,
    env: composeEnvironment(process.env, port),
    fail,
    log,
  })
}

function ensureGeneratedProtos() {
  const generated = join(repoRoot, "packages", "proto", "gen", "go", "ibex", "auth", "v1", "auth.pb.go")
  if (existsSync(generated)) return
  if (!commandExists("buf")) {
    fail("packages/proto is not generated and buf is not installed; run `buf generate` in packages/proto")
  }
  run("buf", ["generate"], {
    cwd: join(repoRoot, "packages", "proto"),
    label: "buf generate",
    timeout: 300_000,
  })
  if (!existsSync(generated)) fail("buf generate did not produce packages/proto/gen/go/ibex/auth/v1")
  log("protos: generated the Go stubs")
}

export function databaseIsStillStarting(message) {
  return /connection reset|connection refused|starting up|failed to open database|could not connect|no such host|server closed the connection/i.test(
    message,
  )
}

async function migrateAndProvision(ownerDsn) {
  const env = {
    ...process.env,
    POSTGRES_DSN: ownerDsn,
    POSTGRES_MIGRATE_DSN: ownerDsn,
  }
  const provisionEnv = {
    ...env,
    IBEX_RUNTIME_DB_PASSWORD: RUNTIME_LOGIN_PASSWORD,
    IBEX_WORKER_DB_PASSWORD: WORKER_LOGIN_PASSWORD,
    IBEX_AUTH_DB_PASSWORD: AUTH_LOGIN_PASSWORD,
    IBEX_BOOTSTRAP_DB_PASSWORD: BOOTSTRAP_LOGIN_PASSWORD,
  }
  // Compose starts publishing before PostgreSQL finishes crash recovery and
  // init. `up` and `provision` are both idempotent, so retry the pair while the
  // failure is a not-ready connection and fail immediately on a real SQL error.
  const deadline = Date.now() + 120_000
  for (;;) {
    // A signal can arrive during the previous retry sleep. Exit the loop rather
    // than let a successful retry continue into startAuth() after teardown.
    if (shuttingDown) {
      log("postgres: shutdown requested; aborting the migration retry loop")
      return
    }
    try {
      run(
        "go",
        ["-C", repoRoot, "run", "./infra/migrations/postgres/cmd/migrate", "-command", "up"],
        { env, label: "migrate up", timeout: 600_000 },
      )
      run(
        "go",
        ["-C", repoRoot, "run", "./infra/migrations/postgres/cmd/migrate", "-command", "provision"],
        { env: provisionEnv, label: "migrate provision", timeout: 300_000 },
      )
      break
    } catch (error) {
      if (!databaseIsStillStarting(error?.message ?? "") || Date.now() > deadline) throw error
      log("postgres: still starting; retrying migrations")
      await sleep(2_000)
    }
  }
  log("postgres: migrations applied and capability logins provisioned")
}

function openLog(name) {
  const path = join(stateDir, `${name}.log`)
  const fd = openSync(path, "a", 0o600)
  return { path, fd }
}

function startChild(name, command, args, options) {
  // Shutdown may already have swept the child list; a spawn now would be
  // orphaned. Refuse it and let the caller stop.
  if (shuttingDown) {
    log(`${name}: not starting; shutdown is in progress`)
    return null
  }
  const logFile = openLog(name)
  const child = spawn(command, args, {
    cwd: options.cwd,
    env: options.env,
    stdio: ["ignore", logFile.fd, logFile.fd],
    detached: true,
  })
  const record = {
    name,
    child,
    logPath: logFile.path,
    fd: logFile.fd,
    // Field 22 of /proc/<pid>/stat, captured at spawn. The final sweep must not
    // signal a pid recycled by an unrelated process after the child exited.
    startTime: processStartTime(child.pid),
  }
  children.push(record)
  let logClosed = false
  const closeLog = () => {
    if (logClosed) return
    logClosed = true
    try {
      closeSync(logFile.fd)
    } catch {
      // already closed
    }
  }
  child.once("exit", (code, signal) => {
    closeLog()
    if (!closing) {
      log(`${name}: exited unexpectedly (code=${code ?? "null"} signal=${signal ?? "none"})`)
      void shutdown(1)
    }
  })
  child.once("error", (error) => {
    closeLog()
    if (!closing) {
      log(`${name}: failed to start: ${error.message}`)
      void shutdown(1)
    }
  })
  return record
}

async function stopChildren() {
  await stopChildRecords(children)
}

function dumpRedactedLogs() {
  for (const record of children) {
    try {
      const tail = redact(readFileSync(record.logPath, "utf8")).trim().split("\n").slice(-25).join("\n")
      if (tail) console.error(`[real-stack] ${record.name} log tail:\n${tail}`)
    } catch {
      // log file may not exist yet
    }
  }
}

// The launcher mints `runId` once and publishes the same shape twice for the
// nondev profile: before Auth starts, and again once the running server pid is
// known. The state-file write itself lives in real-stack-state.mjs.
function publishState(tenants) {
  writeState(stateFile, {
    runId,
    baseURL: BASE_URL,
    apiOrigin: API_URL,
    profile,
    authPid: authServerPid,
    tenants,
  })
}

function developmentAuthEnv(authDsn) {
  return {
    ...process.env,
    IBEX_ENV: "development",
    IBEX_LOG_LEVEL: "INFO",
    POSTGRES_DSN: authDsn,
    IBEX_PORT: String(AUTH_PORT),
    IBEX_GRPC_PORT: String(AUTH_GRPC_PORT),
    REDIS_URL: "",
    JWT_PRIVATE_KEY_PEM: "",
    IBEX_AUTH_ISSUE_TOKEN: "",
    IBEX_AUTH_LIFECYCLE_TOKEN: "",
    IBEX_AUTH_POLICY_SIGNING_KEY_PEM: "",
    IBEX_AUTH_TOTP_ENABLED: "false",
    OTEL_EXPORTER_OTLP_ENDPOINT: "",
  }
}

function nonDevAuthEnv(authDsn) {
  return buildNonDevAuthEnv({
    environ: process.env,
    authDsn,
    authPort: AUTH_PORT,
    authGrpcPort: AUTH_GRPC_PORT,
    redisUrl,
    sessionPrivateKeyFile,
    policySigningKeyFile,
    grpcCertFile,
    grpcKeyFile,
    credentialsMasterKey,
  })
}

async function startAuth(authDsn) {
  const env = profile === "nondev" ? nonDevAuthEnv(authDsn) : developmentAuthEnv(authDsn)
  const record = startChild("auth", "go", ["-C", repoRoot, "run", "./services/auth/cmd/auth"], {
    cwd: repoRoot,
    env,
  })
  if (shuttingDown) return
  await waitForUrl("auth", `http://127.0.0.1:${AUTH_PORT}/health`, { timeoutMs: 180_000 })
  await waitForUrl("auth", `http://127.0.0.1:${AUTH_PORT}/ready`, { timeoutMs: 60_000 })
  if (profile === "nondev" && record) {
    // Verify the listener is the compiled Auth binary, not the `go run` wrapper:
    // freezing the wrapper would leave the real server running.
    authServerPid = await resolveAuthServerPid({ port: AUTH_PORT, parentPid: record.child.pid })
    log(`auth: resolved the running server pid ${authServerPid} for the SIGSTOP proof`)
  }
}

function developmentApiEnv(runtimeDsn) {
  return {
    ...process.env,
    IBEX_ENV: "development",
    IBEX_API_DATABASE_URL: asyncDsn(runtimeDsn),
    IBEX_AUTH_GRPC_ADDR: `127.0.0.1:${AUTH_GRPC_PORT}`,
    // A real PAT is Argon2id-verified in AuthService. The 50 ms default is the
    // PAT-validation budget on the login path in every environment; the v1
    // compose profile overrides it to 2000 ms, which is why it stays latent
    // there. At 50 ms this login fails closed with SERVICE_DEGRADED (auth gRPC
    // DEADLINE_EXCEEDED).
    IBEX_API_AUTH_TIMEOUT_MS: "5000",
    JWT_HMAC_SECRET: randomBytes(32).toString("hex"),
    DASHBOARD_CSRF_SECRET: randomBytes(32).toString("hex"),
    IBEX_OPERATOR_FEATURE_ENABLED: "true",
    IBEX_ALLOWED_ORIGINS: BASE_URL,
    REDIS_URL: "",
    IBEX_API_REDIS_URL: "",
    DASHBOARD_JWT_PUBLIC_KEYS_PEM: "",
    PYTHONUNBUFFERED: "1",
  }
}

function nonDevApiEnv(runtimeDsn) {
  return buildNonDevApiEnv({
    environ: process.env,
    runtimeDatabaseUrl: asyncDsn(runtimeDsn),
    authGrpcPort: AUTH_GRPC_PORT,
    tlsCert,
    authCredentialsJson: apiAuthCredentialsJson,
    operatorCursorSecret,
    dashboardCsrfSecret,
    sessionPublicKeyFile,
    baseUrl: BASE_URL,
    redisUrl,
  })
}

async function startApi(runtimeDsn) {
  const env = profile === "nondev" ? nonDevApiEnv(runtimeDsn) : developmentApiEnv(runtimeDsn)
  startChild(
    "api",
    "uv",
    [
      "run",
      "--directory",
      apiDir,
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(API_PORT),
      "--ssl-keyfile",
      tlsKey,
      "--ssl-certfile",
      tlsCert,
    ],
    { cwd: apiDir, env },
  )
  if (shuttingDown) return
  await waitForUrl("api", `${API_URL}/ready`, { timeoutMs: 180_000, caFile: tlsCert })
}

async function startConsole() {
  const nodeOptions = `${process.env.NODE_OPTIONS ?? ""} --use-openssl-ca`.trim()
  const env = {
    ...process.env,
    NODE_EXTRA_CA_CERTS: tlsCert,
    NODE_OPTIONS: nodeOptions,
    SSL_CERT_FILE: tlsCert,
    IBEX_OPERATOR_API_ORIGIN: API_URL,
    IBEX_OPERATOR_SESSION_COOKIE_NAME: "ibex_session",
    NUXT_TELEMETRY_DISABLED: "1",
  }
  startChild(
    "console",
    "corepack",
    [
      "pnpm",
      "exec",
      "nuxt",
      "dev",
      "--no-tui",
      "--no-fork",
      "--host",
      "127.0.0.1",
      "--port",
      String(CONSOLE_PORT),
      "--https",
      "--https.key",
      tlsKey,
      "--https.cert",
      tlsCert,
    ],
    { cwd: consoleDir, env },
  )
  if (shuttingDown) return
  await waitForUrl("console", `${BASE_URL}/login`, {
    timeoutMs: 240_000,
    caFile: tlsCert,
    accept: (status) => status >= 200 && status < 500,
  })
}

async function shutdown(code = 0) {
  // First statement: a shutdown request must latch before any teardown work, so
  // a retry that wakes up mid-teardown sees it and cannot start a new child.
  shuttingDown = true
  if (closing) return
  closing = true
  if (keepAlive) clearInterval(keepAlive)
  // A frozen Auth cannot act on SIGTERM, so resume it before the sweep. The
  // marker is deleted only after the recorded pid is confirmed gone.
  const frozen = resumeFrozenAuthForShutdown(stateDir)
  log("teardown: stopping child processes")
  await stopChildren()
  await clearFrozenAuthAfterStop(frozen, stateDir)
  if (startedRedis && startedRedisCompose) {
    log("teardown: stopping the Redis service this launcher started")
    const { stopped, removed } = await stopAndRemoveComposeService({
      compose: startedRedisCompose,
      service: "redis",
      cwd: repoRoot,
      env: composeEnvironment(process.env, redisPort),
      run,
    })
    if (removed) {
      discardRedisOwnerMarker({
        markerPath: redisOwnerMarkerPath(),
        stateDir,
        pid: process.pid,
      })
    } else if (stopped) {
      log("teardown: leaving the Redis owner marker; the container is still present")
    }
    log(`teardown: Redis service ${stopped ? "stopped" : "did not stop cleanly"}`)
  }
  if (startedDatabase && startedDatabaseCompose) {
    // Stop only the service this launcher started: Redis and ClickHouse may be
    // running for another purpose and are not ours to touch. This invocation
    // carries no project, matching the `compose up` that started it.
    log("teardown: stopping the PostgreSQL service this launcher started")
    const stopped = await stopComposeService({
      compose: startedDatabaseCompose,
      service: "postgres",
      cwd: repoRoot,
      env: composeEnvironment(),
    })
    log(`teardown: PostgreSQL service ${stopped ? "stopped" : "did not stop cleanly"}`)
  }
  // Remove a fixture-owned tree while still holding launcher.json. Releasing
  // the claim first lets a second launcher claim the directory, write its
  // key/TLS material, and lose both to the removal below. A caller-owned
  // directory is never removed: the fixture cannot prove everything in it.
  if (code === 0 && ownsStateDir) {
    try {
      rmSync(stateDir, { recursive: true, force: true })
      log("teardown: removed the fixture-owned state directory")
    } catch {
      // best effort
    }
  }
  discardLauncherMarker(stateDir)
  if (code === 0 && !ownsStateDir) {
    log(`teardown: leaving the caller-owned state directory at ${stateDir}`)
  } else if (code !== 0) {
    log(`teardown: exit code ${code}; preserving the state directory at ${stateDir}`)
  }
  log("teardown: complete")
  process.exit(code)
}

async function main() {
  profile = resolveProfile()
  prepareStateDir()
  // Claim the state directory for every profile before any material is written
  // into it. A second launcher sharing --state-dir must not overwrite a live
  // run's files: a development launcher writing server.crt into the directory a
  // live nondev run owns would clobber that run's TLS material. The claim uses
  // the same pid + start-time guard as the Auth freeze marker.
  const claim = claimLauncherMarker(stateDir, { runId, profile })
  if (!claim.claimed) fail(claim.refusal)
  resumeFrozenAuthOnStartup()
  ensureGeneratedProtos()
  const ownerDsn = await resolveOwnerDsn()
  const { host, port } = parseDsnHost(ownerDsn)
  await waitForTcp("postgres", host, port)
  generateTls()
  if (profile === "nondev") {
    const material = generateNonDevMaterial({
      run,
      opensslPath: process.env.OPENSSL_BIN || "openssl",
      stateDir,
      files: {
        sessionPrivateKeyFile,
        sessionPublicKeyFile,
        policySigningKeyFile,
        grpcCertFile,
        grpcKeyFile,
        tlsCert,
        tlsKey,
      },
    })
    credentialsMasterKey = material.credentialsMasterKey
    dashboardCsrfSecret = material.dashboardCsrfSecret
    operatorCursorSecret = material.operatorCursorSecret
    log(
      "nondev: generated RS256 session key, policy signing key, gRPC leaf, TOTP master key, and per-org Auth service credentials",
    )
  }
  await migrateAndProvision(ownerDsn)
  if (shuttingDown) return
  if (profile === "nondev") {
    await startTestRedis()
    if (shuttingDown) return
  }

  const suffix = `${Date.now().toString(36)}${process.pid.toString(36)}`.replace(/[^a-z0-9]/g, "")
  const bootstrapDsn = withLogin(ownerDsn, "ibex_bootstrap", BOOTSTRAP_LOGIN_PASSWORD)
  const tenantDefinitions = buildTenants(suffix, stateDir)
  // Per-org Auth service credentials are minted only for nondev; development
  // supplies no pair so bootstrap skips credential reconciliation.
  const tenantAuth =
    profile === "nondev" ? generateTenantAuthCredentials(tenantDefinitions) : {}
  if (profile === "nondev") {
    // Per-tenant lifecycle credentials for the real-auth-session org-fence
    // probe; written 0600 and never published to state or logs.
    writeTenantLifecycleTokenFiles(stateDir, tenantDefinitions, tenantAuth)
  }
  const tenants = tenantDefinitions.map((tenant) =>
    bootstrapTenant(tenant, bootstrapDsn, {
      run,
      fail,
      log,
      repoRoot,
      auth: profile === "nondev" ? tenantAuth[tenant.key] : undefined,
    }),
  )
  seedTenants(ownerDsn, tenants, { run, stateDir, apiDir, seedHelper })
  if (profile === "nondev") {
    apiAuthCredentialsJson = buildApiAuthCredentialsJson(tenants, tenantAuth)
  }
  publishState(tenants)
  log(`tenants: seeded sessions and memories for ${tenants.map((t) => t.key).join(", ")}`)

  await startAuth(withLogin(ownerDsn, "ibex_auth", AUTH_LOGIN_PASSWORD))
  if (shuttingDown) return
  if (profile === "nondev") {
    const enrolled = enrollTotpForTenants({
      run,
      fail,
      log,
      repoRoot,
      stateDir,
      authGrpcAddr: `127.0.0.1:${AUTH_GRPC_PORT}`,
      caFile: tlsCert,
      tenants,
    })
    if (shuttingDown) return
    publishState(enrolled)
  }
  await startApi(withLogin(ownerDsn, "ibex_runtime", RUNTIME_LOGIN_PASSWORD))
  if (shuttingDown) return
  await startConsole()
  if (shuttingDown) return

  log(`READY base=${BASE_URL} state=${stateFile}`)
  keepAlive = setInterval(() => {}, 1 << 30)
}

// Only run the stack when this file is the entrypoint. The unit test imports
// the pure helpers above without starting anything or attaching handlers.
const invokedDirectly =
  process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)

if (invokedDirectly) {
  process.on("SIGINT", () => void shutdown(0))
  process.on("SIGTERM", () => void shutdown(0))
  process.on("uncaughtException", (error) => {
    console.error(`[real-stack] uncaught: ${redact(error?.stack ?? error)}`)
    dumpRedactedLogs()
    void shutdown(1)
  })
  process.on("unhandledRejection", (error) => {
    console.error(`[real-stack] unhandled rejection: ${redact(error?.stack ?? error)}`)
    dumpRedactedLogs()
    void shutdown(1)
  })

  main().catch((error) => {
    console.error(`[real-stack] FAILED: ${redact(error?.message ?? error)}`)
    dumpRedactedLogs()
    void shutdown(1)
  })
}
