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
 * Writes only inside a mkdtemp directory (or the directory the Playwright
 * config supplies through IBEX_REAL_STATE_DIR), prints only non-secret
 * readiness lines, and stops every child process it started on exit, on SIGINT,
 * and on SIGTERM. `make compose-test-down` runs without `-v`, so the test
 * database volume and its argon2id hashes survive; the database itself is only
 * stopped when this process started it. The PATs live only in the 0600 files the
 * bootstrap command writes; they are never read into a log line here.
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

const CONSOLE_PORT = 3284
const API_PORT = 8010
const AUTH_PORT = 8081
const AUTH_GRPC_PORT = 9091
const BASE_URL = `https://127.0.0.1:${CONSOLE_PORT}`
const API_URL = `https://127.0.0.1:${API_PORT}`

const RUNTIME_LOGIN_PASSWORD = "capability-test-only-runtime"
const AUTH_LOGIN_PASSWORD = "capability-test-only-auth"
const BOOTSTRAP_LOGIN_PASSWORD = "capability-test-only-bootstrap"
const WORKER_LOGIN_PASSWORD = "capability-test-only-worker"

const stateArgIndex = process.argv.indexOf("--state-dir")
const providedStateDir =
  (stateArgIndex >= 0 ? process.argv[stateArgIndex + 1] : undefined) ??
  process.env.IBEX_REAL_STATE_DIR?.trim()
const stateDir = providedStateDir
  ? resolve(providedStateDir)
  : mkdtempSync(join(tmpdir(), "ibex-real-stack-"))
mkdirSync(stateDir, { recursive: true, mode: 0o700 })
chmodSync(stateDir, 0o700)

const tlsKey = join(stateDir, "server.key")
const tlsCert = join(stateDir, "server.crt")
const stateFile = join(stateDir, "state.json")

const children = []
let startedDatabase = false
let closing = false
let keepAlive

function log(message) {
  console.log(`[real-stack] ${message}`)
}

function redact(value) {
  return String(value).replace(
    /postgres(?:ql)?(?:\+asyncpg)?:\/\/[^@\s'"`]+@/gi,
    "postgres://<redacted>@",
  )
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
  log("postgres: starting the repository test stack (make compose-test-up)")
  if (!commandExists("make")) fail("make is required to start the repository test stack")
  if (commandExists("systemctl")) {
    spawnSync("systemctl", ["--user", "start", "podman.socket"], { encoding: "utf8" })
  }
  run("make", ["compose-test-up"], {
    cwd: repoRoot,
    label: "make compose-test-up",
    timeout: 600_000,
  })
  startedDatabase = true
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

function databaseIsStillStarting(message) {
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

async function startAuth(authDsn) {
  const env = {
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
  startChild("auth", "go", ["-C", repoRoot, "run", "./services/auth/cmd/auth"], {
    cwd: repoRoot,
    env,
  })
  await waitForUrl("auth", `http://127.0.0.1:${AUTH_PORT}/health`, { timeoutMs: 180_000 })
  await waitForUrl("auth", `http://127.0.0.1:${AUTH_PORT}/ready`, { timeoutMs: 60_000 })
}

async function startApi(runtimeDsn) {
  const env = {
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
  await waitForUrl("console", `${BASE_URL}/login`, {
    timeoutMs: 240_000,
    caFile: tlsCert,
    accept: (status) => status >= 200 && status < 500,
  })
}

async function shutdown(code = 0) {
  if (closing) return
  closing = true
  if (keepAlive) clearInterval(keepAlive)
  log("teardown: stopping child processes")
  await stopChildren()
  if (startedDatabase) {
    log("teardown: stopping the repository test stack (make compose-test-down)")
    let stopped = false
    for (let attempt = 1; attempt <= 2 && !stopped; attempt += 1) {
      const result = spawnSync("make", ["compose-test-down"], {
        cwd: repoRoot,
        encoding: "utf8",
        timeout: 20_000,
      })
      stopped = result.status === 0
      if (!stopped && attempt === 1) await sleep(2_000)
    }
    log(`teardown: repository test stack ${stopped ? "stopped" : "did not stop cleanly"}`)
  }
  if (code === 0) {
    try {
      rmSync(stateDir, { recursive: true, force: true })
      log("teardown: removed the temporary state directory")
    } catch {
      // best effort
    }
  } else {
    log(`teardown: exit code ${code}; preserving the state directory at ${stateDir}`)
  }
  log("teardown: complete")
  process.exit(code)
}

async function main() {
  ensureGeneratedProtos()
  const ownerDsn = await resolveOwnerDsn()
  const ownerUrl = new URL(ownerDsn)
  await waitForTcp("postgres", ownerUrl.hostname, Number(ownerUrl.port || 5432))
  generateTls()
  await migrateAndProvision(ownerDsn)

  const suffix = `${Date.now().toString(36)}${process.pid.toString(36)}`.replace(/[^a-z0-9]/g, "")
  const bootstrapDsn = withLogin(ownerDsn, "ibex_bootstrap", BOOTSTRAP_LOGIN_PASSWORD)
  const tenants = buildTenants(suffix).map((tenant) => bootstrapTenant(tenant, bootstrapDsn))
  seedTenants(ownerDsn, tenants)
  writeState(tenants)
  log(`tenants: seeded sessions and memories for ${tenants.map((t) => t.key).join(", ")}`)

  await startAuth(withLogin(ownerDsn, "ibex_auth", AUTH_LOGIN_PASSWORD))
  await startApi(withLogin(ownerDsn, "ibex_runtime", RUNTIME_LOGIN_PASSWORD))
  await startConsole()

  log(`READY base=${BASE_URL} state=${stateFile}`)
  keepAlive = setInterval(() => {}, 1 << 30)
}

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
