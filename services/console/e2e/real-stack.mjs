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
 * service and stopped only when this process started it, so the volume and its
 * argon2id hashes survive and Redis/ClickHouse are never touched. The PATs live
 * only in the 0600 files the bootstrap command writes; they are never read into
 * a log line here.
 *
 * `IBEX_REAL_PROFILE=nondev` switches the same fixture to the Auth-owned session
 * profile: staging AuthService and API, RS256 session issuance over TLS gRPC to
 * AuthService, and a real Redis. The default `development` profile is unchanged.
 *
 * Prerequisites: `pnpm install` at the repository root (the Console needs its
 * node_modules), `go`, `buf`, `uv`, `openssl`, and either Podman + Compose or a
 * reachable PostgreSQL named by IBEX_REAL_DSN (an owner-capable DSN).
 */

import { spawn, spawnSync } from "node:child_process"
import { randomUUID, randomBytes, createHash } from "node:crypto"
import { once } from "node:events"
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
const REDIS_PORT = 6380
const REDIS_URL = `redis://127.0.0.1:${REDIS_PORT}/0`
const NONDEV_ENVIRONMENT = "staging"

const RUNTIME_LOGIN_PASSWORD = "capability-test-only-runtime"
const AUTH_LOGIN_PASSWORD = "capability-test-only-auth"
const BOOTSTRAP_LOGIN_PASSWORD = "capability-test-only-bootstrap"
const WORKER_LOGIN_PASSWORD = "capability-test-only-worker"

// The marker the Playwright config writes into the state directory it creates,
// and that this launcher writes into one it creates itself. Its presence is the
// only proof that a directory belongs to this fixture and may be removed.
export const STATE_DIR_MARKER = "created-by-real-stack"
// The spec records the frozen Auth here immediately before it SIGSTOPs Auth. The
// path is fixed and deliberately outside the per-run state directory: that
// directory is mkdtemp'd fresh each run, so a marker inside it would be stranded
// in a directory the next run never opens, and a hard-killed run would leave Auth
// stopped with its ports bound. The file is 0600 and carries the pid, the pid's
// start time, and the state directory that froze it.
export const AUTH_FREEZE_MARKER_NAME = "ibex-real-stack-auth-frozen.json"

/** The freeze marker's stable path. `baseDir` is injectable for tests and proofs. */
export function authFreezeMarkerPath(baseDir = tmpdir()) {
  return join(baseDir, AUTH_FREEZE_MARKER_NAME)
}

let stateDir
let tlsKey
let tlsCert
let stateFile
let ownsStateDir = false

const children = []
let startedCompose = null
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
let authIssueToken = ""
let authLifecycleToken = ""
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

function commandExists(name) {
  return spawnSync("which", [name], { encoding: "utf8" }).status === 0
}

function sleep(ms) {
  return new Promise((resolvePromise) => setTimeout(resolvePromise, ms))
}

function writeStateMarker(directory) {
  writeFileSync(join(directory, STATE_DIR_MARKER), `${STATE_DIR_MARKER}\n`, { mode: 0o600 })
}

// Field 22 of /proc/<pid>/stat: the process start time in clock ticks. Comparing
// it rules out a pid recycled by an unrelated process between the freeze and the
// resume. `comm` can contain spaces and parentheses, so split only after the last
// `)`: the fields that follow begin at field 3, which makes field 22 index 19.
// Returns null when the process is gone or /proc is unreadable.
export function processStartTime(pid) {
  let stat
  try {
    stat = readFileSync(`/proc/${pid}/stat`, "utf8")
  } catch {
    return null
  }
  const close = stat.lastIndexOf(")")
  if (close < 0) return null
  const fields = stat.slice(close + 2).trim().split(/\s+/)
  return fields[19] ?? null
}

function processCommandLine(pid) {
  try {
    return readFileSync(`/proc/${pid}/cmdline`, "utf8")
  } catch {
    return null
  }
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
  if (!cmdline.includes("auth")) return `pid ${pid} is not the Auth binary`
  return null
}

// Resume an Auth this fixture (or a previous run) left in SIGSTOP. SIGSTOP is
// uncatchable, so a hard kill of the spec or the launcher can strand Auth
// stopped with its ports bound. A marker that fails a check is never signalled.
// The marker is deleted in every path: a stale marker must not survive into the
// next start, and a gone process is tolerated, not an error.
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
  stateFile = join(stateDir, "state.json")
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

function commandSucceeds(command, args) {
  return spawnSync(command, args, { encoding: "utf8", stdio: "ignore" }).status === 0
}

// Mirror infra/scripts/dev-tool.sh `podman_engine`: a rootless install uses
// plain `podman`; a rootful store is reached with `sudo -n podman`.
function podmanEngine() {
  if (process.env.IBEX_PODMAN_SUDO === "1") return ["sudo", "-n", "podman"]
  const rootless = spawnSync("podman", ["info", "--format", "{{.Host.Security.Rootless}}"], {
    encoding: "utf8",
  })
  if (rootless.status === 0 && rootless.stdout.trim() === "true") {
    const rootful = spawnSync(
      "sudo",
      ["-n", "podman", "info", "--format", "{{.Host.Security.Rootless}}"],
      { encoding: "utf8" },
    )
    if (rootful.status === 0 && rootful.stdout.trim() === "false") return ["sudo", "-n", "podman"]
  }
  return ["podman"]
}

function dockerComposeInvocation(files) {
  if (
    commandExists("docker") &&
    commandSucceeds("docker", ["compose", "version"]) &&
    commandSucceeds("docker", ["info"])
  ) {
    return { program: "docker", prefix: ["compose", ...files] }
  }
  return null
}

function podmanComposeInvocation(files) {
  if (commandExists("podman") && commandSucceeds("podman", ["compose", "version"])) {
    const engine = podmanEngine()
    return { program: engine[0], prefix: [...engine.slice(1), "compose", ...files] }
  }
  if (commandExists("podman-compose")) {
    return { program: "podman-compose", prefix: files }
  }
  return null
}

// Resolve the compose front-end the way infra/scripts/dev-tool.sh does, pinning
// the test compose file and env file so the project name and ports match the
// Makefile targets. An explicit IBEX_RUNTIME wins: when it names docker or
// podman, that front-end is chosen first instead of picking Docker merely
// because it happens to be installed. The operator reads need only PostgreSQL,
// so the launcher starts that one service; Redis and ClickHouse are never
// started or stopped.
function resolveComposeInvocation() {
  const files = ["-f", testComposeFile, "--env-file", testComposeEnv]
  const requested = (process.env.IBEX_RUNTIME ?? "auto").trim().toLowerCase()

  if (requested === "docker") {
    const invocation = dockerComposeInvocation(files)
    if (!invocation) fail("IBEX_RUNTIME=docker but Docker Compose v2 is unavailable")
    return invocation
  }
  if (requested === "podman") {
    const invocation = podmanComposeInvocation(files)
    if (!invocation) fail("IBEX_RUNTIME=podman but Podman Compose is unavailable")
    return invocation
  }

  const docker = dockerComposeInvocation(files)
  if (docker) return docker
  const podman = podmanComposeInvocation(files)
  if (podman) return podman
  fail("no supported container runtime found; install Docker Compose v2 or Podman + podman-compose")
}

// A `compose ps -q <service>` line means the service container is already
// running. The launcher must not claim it: `up -d` on a running container is a
// no-op, and marking it owned would stop someone else's database on shutdown.
function composeServiceIsAlreadyRunning(compose, service) {
  const result = spawnSync(compose.program, [...compose.prefix, "ps", "-q", service], {
    cwd: repoRoot,
    encoding: "utf8",
    timeout: 30_000,
  })
  if (result.status !== 0) return false
  // Some compose front-ends print a provider banner on stdout. Only a
  // container-id line proves the service is running, so match an id rather than
  // any non-empty output.
  return /(?:^|\n)[0-9a-f]{12,64}(?:\r?\n|$)/.test(result.stdout ?? "")
}

function postgresIsAlreadyRunning(compose) {
  return composeServiceIsAlreadyRunning(compose, "postgres")
}

function startTestPostgres() {
  const compose = resolveComposeInvocation()
  const alreadyRunning = postgresIsAlreadyRunning(compose)
  try {
    run(compose.program, [...compose.prefix, "up", "-d", "postgres"], {
      cwd: repoRoot,
      label: "compose up -d postgres",
      timeout: 600_000,
    })
  } catch (error) {
    // A failed start can still leave a container behind. Undo only the service
    // this process tried to start, then report the original failure unchanged.
    try {
      run(compose.program, [...compose.prefix, "stop", "postgres"], {
        cwd: repoRoot,
        label: "compose stop postgres (startup cleanup)",
        timeout: 60_000,
      })
    } catch {
      // The start error is the one that explains the failure.
    }
    throw error
  }
  startedCompose = compose
  // Own the database only when this process started it. A container that was
  // already running is left to its owner.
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

function generateRandomToken() {
  return randomBytes(32).toString("hex")
}

function opensslPath() {
  return process.env.OPENSSL_BIN || "openssl"
}

// Generate an RSA 2048 private key (0600) and, when asked, the public key as a
// 0644 file the API can load through DASHBOARD_JWT_PUBLIC_KEYS_FILE.
function generateRsaKeyPair(privateFile, publicFile) {
  run(
    opensslPath(),
    ["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", privateFile],
    { label: "openssl genpkey" },
  )
  chmodSync(privateFile, 0o600)
  if (!publicFile) return
  const publicPem = run(opensslPath(), ["pkey", "-in", privateFile, "-pubout"], {
    label: "openssl pkey",
  })
  writeFileSync(publicFile, publicPem, { mode: 0o644 })
  chmodSync(publicFile, 0o644)
}

// Sign a dedicated gRPC leaf with the fixture's one-day CA. A CA:TRUE leaf is
// rejected by some TLS clients, so the CA only signs; it never serves. The leaf
// carries an IP SAN because modern clients reject a CN-only certificate.
function generateGrpcLeaf() {
  const csr = join(stateDir, "grpc-server.csr")
  const extensions = join(stateDir, "grpc-server.ext")
  run(
    opensslPath(),
    ["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", grpcKeyFile],
    { label: "openssl genpkey (grpc leaf)" },
  )
  chmodSync(grpcKeyFile, 0o600)
  run(
    opensslPath(),
    ["req", "-new", "-key", grpcKeyFile, "-subj", "/CN=127.0.0.1", "-out", csr],
    { label: "openssl req (grpc leaf)" },
  )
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
    opensslPath(),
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
      grpcCertFile,
    ],
    { label: "openssl x509 (grpc leaf)" },
  )
  chmodSync(grpcCertFile, 0o644)
  rmSync(csr, { force: true })
  rmSync(extensions, { force: true })
}

// Generate the per-run nondev material. Tokens live only in this process and the
// spawn env; the keys live in 0600 files. Nothing here is written to state.json.
function generateNonDevMaterial() {
  authIssueToken = generateRandomToken()
  authLifecycleToken = generateRandomToken()
  while (authLifecycleToken === authIssueToken) authLifecycleToken = generateRandomToken()
  dashboardCsrfSecret = generateRandomToken()
  operatorCursorSecret = generateRandomToken()
  generateRsaKeyPair(sessionPrivateKeyFile, sessionPublicKeyFile)
  generateRsaKeyPair(policySigningKeyFile, null)
  generateGrpcLeaf()
  const lifecycleFile = join(stateDir, "lifecycle.token")
  writeFileSync(lifecycleFile, `${authLifecycleToken}\n`, { mode: 0o600 })
  chmodSync(lifecycleFile, 0o600)
  log(
    "nondev: generated RS256 session key, policy signing key, gRPC leaf, and distinct service tokens",
  )
}

// Start the repository's own Redis on 6380, but only when nothing already
// answers there. A pre-existing listener (compose or host) is left alone, and
// only a service this launcher started is stopped on teardown. ClickHouse is
// never touched.
async function startTestRedis() {
  redisUrl = REDIS_URL
  // Never adopt a foreign listener. A developer's own Redis would silently
  // receive this run's session keys, and a broken one could leave Redis inert
  // while the proof still passed. Only an instance this run starts is used.
  if (await portIsListening("127.0.0.1", REDIS_PORT)) {
    fail(
      `redis: 127.0.0.1:${REDIS_PORT} is already in use and this run did not start it; ` +
        `stop the listener on port ${REDIS_PORT} (lsof -iTCP:${REDIS_PORT} -sTCP:LISTEN) and retry`,
    )
  }
  const compose = resolveComposeInvocation()
  if (composeServiceIsAlreadyRunning(compose, "redis")) {
    fail(
      `redis: the compose redis service is already running on port ${REDIS_PORT} but this run did not start it; ` +
        `stop it (compose stop redis) and retry`,
    )
  }
  try {
    run(compose.program, [...compose.prefix, "up", "-d", "redis"], {
      cwd: repoRoot,
      label: "compose up -d redis",
      timeout: 300_000,
    })
  } catch (error) {
    try {
      run(compose.program, [...compose.prefix, "stop", "redis"], {
        cwd: repoRoot,
        label: "compose stop redis (startup cleanup)",
        timeout: 60_000,
      })
    } catch {
      // The start error is the one that explains the failure.
    }
    throw error
  }
  startedCompose = compose
  startedRedis = true
  log(`redis: this run started the session store on 127.0.0.1:${REDIS_PORT}`)
  await waitForTcp("redis", "127.0.0.1", REDIS_PORT, 120_000)
}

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
async function findDescendantPid(parentPid) {
  const deadline = Date.now() + 15_000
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

function parseBootstrapIds(stdout) {
  const read = (label) => {
    const match = new RegExp(`${label}:\\s+([0-9a-f-]{36})`, "i").exec(stdout)
    if (!match) fail(`bootstrap did not report ${label}`)
    return match[1]
  }
  return { orgId: read("Organization"), userId: read("Owner user"), agentId: read("Agent") }
}

function bootstrapTenant(tenant, bootstrapDsn) {
  const stdout = run(
    "go",
    ["-C", repoRoot, "run", "./services/auth/cmd/bootstrap"],
    {
      env: {
        ...process.env,
        POSTGRES_DSN: bootstrapDsn,
        IBEX_BOOTSTRAP_ORG_NAME: tenant.name,
        IBEX_BOOTSTRAP_ORG_SLUG: tenant.slug,
        IBEX_BOOTSTRAP_USER_EMAIL: tenant.email,
        IBEX_BOOTSTRAP_USER_NAME: tenant.userName,
        IBEX_BOOTSTRAP_AGENT_NAME: tenant.agentName,
        IBEX_BOOTSTRAP_AGENT_SLUG: tenant.agentSlug,
        IBEX_BOOTSTRAP_PAT_NAME: tenant.patName,
        IBEX_BOOTSTRAP_PAT_FILE: tenant.patFile,
        IBEX_BOOTSTRAP_ALLOW_SECOND_ORG: "true",
      },
      label: `bootstrap ${tenant.key}`,
      timeout: 300_000,
    },
  )
  const ids = parseBootstrapIds(stdout)
  if (!existsSync(tenant.patFile)) fail(`bootstrap ${tenant.key} did not write its PAT file`)
  chmodSync(tenant.patFile, 0o600)
  log(`tenant ${tenant.key}: bootstrapped org=${ids.orgId} agent=${ids.agentId}`)
  return { ...tenant, ...ids }
}

function seedTenants(ownerDsn, tenants) {
  const seedFile = join(stateDir, "seed.json")
  writeFileSync(
    seedFile,
    JSON.stringify({
      tenants: tenants.map((tenant) => ({
        key: tenant.key,
        name: tenant.name,
        orgId: tenant.orgId,
        agentId: tenant.agentId,
        memoryId: tenant.memoryId,
        sessionId: tenant.sessionId,
        sessionExternalId: tenant.sessionExternalId,
        contentHash: tenant.contentHash,
      })),
    }),
    { mode: 0o600 },
  )
  chmodSync(seedFile, 0o600)
  run("uv", ["run", "--directory", apiDir, "python", seedHelper], {
    env: {
      ...process.env,
      IBEX_REAL_OWNER_DSN: ownerDsn,
      IBEX_REAL_SEED_FILE: seedFile,
    },
    label: "seed tenants",
    timeout: 300_000,
  })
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
  const record = { name, child, logPath: logFile.path, fd: logFile.fd }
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

function signalChild(record, signal) {
  try {
    process.kill(-record.child.pid, signal)
  } catch {
    try {
      record.child.kill(signal)
    } catch {
      // already gone
    }
  }
}

async function stopChildren() {
  for (const record of [...children].reverse()) {
    if (record.child.exitCode !== null) continue
    signalChild(record, "SIGTERM")
  }
  await Promise.race([
    Promise.all(
      children.map((record) =>
        record.child.exitCode !== null ? Promise.resolve() : once(record.child, "exit").catch(() => {}),
      ),
    ),
    sleep(6_000),
  ])
  for (const record of children) {
    if (record.child.exitCode === null) signalChild(record, "SIGKILL")
  }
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

function writeState(tenants) {
  const state = {
    generatedAt: new Date().toISOString(),
    baseURL: BASE_URL,
    apiOrigin: API_URL,
    services: {
      postgres: "real",
      authservice: "real",
      api: "real",
      bff: "real",
      browser: "real",
    },
    skipped: ["TEI/embeddings", "memory service", "workers", "ClickHouse"],
    ...(profile === "nondev"
      ? { profile, environment: NONDEV_ENVIRONMENT, authPid: authServerPid }
      : {}),
    tenants: tenants.map((tenant) => ({
      key: tenant.key,
      name: tenant.name,
      slug: tenant.slug,
      orgId: tenant.orgId,
      userId: tenant.userId,
      agentId: tenant.agentId,
      agentName: tenant.agentName,
      agentSlug: tenant.agentSlug,
      memoryId: tenant.memoryId,
      sessionId: tenant.sessionId,
      sessionExternalId: tenant.sessionExternalId,
      patFile: tenant.patFile,
    })),
  }
  writeFileSync(stateFile, JSON.stringify(state, null, 2), { mode: 0o600 })
  chmodSync(stateFile, 0o600)
}

function buildTenants(suffix) {
  const definitions = [
    {
      key: "alpha",
      name: "Real Stack Alpha",
      slug: `real-e2e-alpha-${suffix}`,
      email: `alpha-${suffix}@example.com`,
      userName: "Alpha Real Owner",
      agentName: "Alpha Real Agent",
      agentSlug: `alpha-real-agent-${suffix}`,
      patName: "Real Stack Alpha PAT",
    },
    {
      key: "beta",
      name: "Real Stack Beta",
      slug: `real-e2e-beta-${suffix}`,
      email: `beta-${suffix}@example.com`,
      userName: "Beta Real Owner",
      agentName: "Beta Real Agent",
      agentSlug: `beta-real-agent-${suffix}`,
      patName: "Real Stack Beta PAT",
    },
  ]
  return definitions.map((tenant) => ({
    ...tenant,
    patFile: join(stateDir, `${tenant.key}.pat`),
    memoryId: randomUUID(),
    sessionId: randomUUID(),
    sessionExternalId: `ext-${tenant.key}-${suffix}`,
    contentHash: createHash("sha256").update(`${tenant.slug}:${tenant.key}`).digest("hex"),
  }))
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
  return {
    ...process.env,
    IBEX_ENV: NONDEV_ENVIRONMENT,
    IBEX_LOG_LEVEL: "INFO",
    POSTGRES_DSN: authDsn,
    IBEX_PORT: String(AUTH_PORT),
    IBEX_GRPC_PORT: String(AUTH_GRPC_PORT),
    REDIS_URL: redisUrl,
    JWT_PRIVATE_KEY_PEM: "",
    JWT_PRIVATE_KEY_FILE: sessionPrivateKeyFile,
    IBEX_AUTH_ISSUE_TOKEN: authIssueToken,
    IBEX_AUTH_LIFECYCLE_TOKEN: authLifecycleToken,
    IBEX_AUTH_POLICY_SIGNING_KEY_PEM: "",
    IBEX_AUTH_POLICY_SIGNING_KEY_FILE: policySigningKeyFile,
    IBEX_AUTH_GRPC_TLS_CERT_FILE: grpcCertFile,
    IBEX_AUTH_GRPC_TLS_KEY_FILE: grpcKeyFile,
    IBEX_AUTH_TOTP_ENABLED: "false",
    OTEL_EXPORTER_OTLP_ENDPOINT: "",
  }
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
    authServerPid = findListenerPid(AUTH_PORT) ?? (await findDescendantPid(record.child.pid))
    log("auth: resolved the running server pid for the SIGSTOP proof")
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
  const env = {
    ...process.env,
    IBEX_ENV: NONDEV_ENVIRONMENT,
    IBEX_API_DATABASE_URL: asyncDsn(runtimeDsn),
    IBEX_AUTH_GRPC_ADDR: `127.0.0.1:${AUTH_GRPC_PORT}`,
    IBEX_AUTH_GRPC_CA_FILE: tlsCert,
    // 2000 ms bounds the Auth gRPC call, including the Argon2id PAT validation
    // on login, and stays below the BFF's five-second fetch timeout, so a
    // frozen or loaded AuthService surfaces as a 503 from the API instead of
    // racing the relay and becoming a transport error. This matches the v1
    // compose profile; the development profile above uses 5000.
    IBEX_API_AUTH_TIMEOUT_MS: "2000",
    IBEX_AUTH_ISSUE_TOKEN: authIssueToken,
    IBEX_AUTH_LIFECYCLE_TOKEN: authLifecycleToken,
    IBEX_OPERATOR_CURSOR_SECRET: operatorCursorSecret,
    DASHBOARD_CSRF_SECRET: dashboardCsrfSecret,
    DASHBOARD_COOKIE_SECURE: "true",
    DASHBOARD_JWT_PUBLIC_KEYS_FILE: sessionPublicKeyFile,
    IBEX_OPERATOR_FEATURE_ENABLED: "true",
    IBEX_ALLOWED_ORIGINS: BASE_URL,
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
  return env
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
  if (discardFrozenAuthMarker(stateDir)) log("teardown: removed the freeze marker")
  log("teardown: stopping child processes")
  await stopChildren()
  if (startedRedis && startedCompose) {
    log("teardown: stopping the Redis service this launcher started")
    let stopped = false
    for (let attempt = 1; attempt <= 2 && !stopped; attempt += 1) {
      const result = spawnSync(
        startedCompose.program,
        [...startedCompose.prefix, "stop", "redis"],
        { cwd: repoRoot, encoding: "utf8", timeout: 30_000 },
      )
      stopped = result.status === 0
      if (!stopped && attempt === 1) await sleep(2_000)
    }
    log(`teardown: Redis service ${stopped ? "stopped" : "did not stop cleanly"}`)
  }
  if (startedDatabase && startedCompose) {
    // Stop only the service this launcher started: Redis and ClickHouse may be
    // running for another purpose and are not ours to touch.
    log("teardown: stopping the PostgreSQL service this launcher started")
    let stopped = false
    for (let attempt = 1; attempt <= 2 && !stopped; attempt += 1) {
      const result = spawnSync(
        startedCompose.program,
        [...startedCompose.prefix, "stop", "postgres"],
        { cwd: repoRoot, encoding: "utf8", timeout: 30_000 },
      )
      stopped = result.status === 0
      if (!stopped && attempt === 1) await sleep(2_000)
    }
    log(`teardown: PostgreSQL service ${stopped ? "stopped" : "did not stop cleanly"}`)
  }
  if (code === 0 && ownsStateDir) {
    try {
      rmSync(stateDir, { recursive: true, force: true })
      log("teardown: removed the fixture-owned state directory")
    } catch {
      // best effort
    }
  } else if (code === 0) {
    log(`teardown: leaving the caller-owned state directory at ${stateDir}`)
  } else {
    log(`teardown: exit code ${code}; preserving the state directory at ${stateDir}`)
  }
  log("teardown: complete")
  process.exit(code)
}

async function main() {
  profile = resolveProfile()
  prepareStateDir()
  resumeFrozenAuthOnStartup()
  ensureGeneratedProtos()
  const ownerDsn = await resolveOwnerDsn()
  const { host, port } = parseDsnHost(ownerDsn)
  await waitForTcp("postgres", host, port)
  generateTls()
  if (profile === "nondev") generateNonDevMaterial()
  await migrateAndProvision(ownerDsn)
  if (shuttingDown) return
  if (profile === "nondev") {
    await startTestRedis()
    if (shuttingDown) return
  }

  const suffix = `${Date.now().toString(36)}${process.pid.toString(36)}`.replace(/[^a-z0-9]/g, "")
  const bootstrapDsn = withLogin(ownerDsn, "ibex_bootstrap", BOOTSTRAP_LOGIN_PASSWORD)
  const tenants = buildTenants(suffix).map((tenant) => bootstrapTenant(tenant, bootstrapDsn))
  seedTenants(ownerDsn, tenants)
  writeState(tenants)
  log(`tenants: seeded sessions and memories for ${tenants.map((t) => t.key).join(", ")}`)

  await startAuth(withLogin(ownerDsn, "ibex_auth", AUTH_LOGIN_PASSWORD))
  if (shuttingDown) return
  if (profile === "nondev") writeState(tenants)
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
