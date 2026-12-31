/**
 * Process, Compose and launcher proof for the real-stack fixture.
 *
 * These tests cover DSN parsing, transient database detection, the Compose
 * version floor, service start/stop/removal, loopback enforcement, the fixture
 * Redis start, launcher claims, child process reaping, and log redaction.
 *
 * State, marker and ownership proofs (which run may adopt a state directory,
 * signal a frozen Auth, or own a Redis container) live in
 * `real-stack-ownership.test.mjs`.
 */
import test, { after } from "node:test"
import assert from "node:assert/strict"
import { spawn, spawnSync } from "node:child_process"
import {
  chmodSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import {
  composeEnvironment,
  databaseIsStillStarting,
  isAuthServerCommandLine,
  parseDsnHost,
  processIdentity,
  processStartTime,
  procStartTimeAvailable,
  redisOwnerMarkerPath,
  redact,
  resolveRedisPort,
  stopChildRecords,
} from "./real-stack.mjs"
import {
  claimLauncherMarker,
  deleteLauncherMarkerIfUnchanged,
  discardLauncherMarker,
  launcherMarkerPath,
} from "./real-stack-state.mjs"
import {
  apiAuthCredentialsJson,
  buildNonDevApiEnv,
  buildNonDevAuthEnv,
  generateTenantAuthCredentials,
  writeTenantLifecycleTokenFiles,
} from "./real-stack-nondev.mjs"
import { bootstrapTenant } from "./real-stack-tenants.mjs"
import {
  assertRedisLoopback,
  composeInvocationPrefix,
  lookupComposeServiceContainer,
  resolveComposeInvocation,
  startComposeService,
  startFixtureRedis,
  stopAndRemoveComposeService,
} from "./real-stack-compose.mjs"
import { killQuietly } from "./real-stack-test-helpers.mjs"

const scratch = mkdtempSync(join(tmpdir(), "ibex-real-stack-unit-"))
after(() => rmSync(scratch, { recursive: true, force: true }))

// The recycled-pid proof reads /proc/<pid>/stat for a start time to show it is
// not reused. Without /proc there is no start time to compare, so the test
// skips with this reason. Where /proc exists it runs unchanged.
const procAvailable = procStartTimeAvailable()
const procUnavailable = procAvailable
  ? false
  : "requires a readable /proc to record and compare a process start time"
// The fixture Redis owner marker stores the launcher's /proc start time so a
// recycled pid cannot inherit the claim; without /proc the writer refuses, so
// the Redis start proofs cannot run there.
const redisMarkerUnavailable = procAvailable
  ? false
  : "the Redis owner marker records a /proc start time, which this host does not provide"

test("parseDsnHost reads a host and port from a plain DSN", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable"), {
    host: "127.0.0.1",
    port: 5433,
  })
})

test("parseDsnHost strips the asyncpg driver prefix", () => {
  assert.deepEqual(parseDsnHost("postgresql+asyncpg://ibex:ibex@db.internal:6543/ibex"), {
    host: "db.internal",
    port: 6543,
  })
})

test("parseDsnHost defaults the port to 5432 when the DSN omits it", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@db.internal/ibex"), {
    host: "db.internal",
    port: 5432,
  })
})

test("parseDsnHost strips the brackets an IPv6 hostname carries", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@[::1]:5555/ibex"), {
    host: "::1",
    port: 5555,
  })
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@[2001:db8::1]/ibex"), {
    host: "2001:db8::1",
    port: 5432,
  })
})

test("composeInvocationPrefix omits -p when no project is supplied", () => {
  assert.deepEqual(
    composeInvocationPrefix(["compose"], ["-f", "compose.yml", "--env-file", "env"], undefined),
    ["compose", "-f", "compose.yml", "--env-file", "env"],
  )
})

test("composeInvocationPrefix pins an explicit project before the compose files", () => {
  assert.deepEqual(
    composeInvocationPrefix(
      ["compose"],
      ["-f", "compose.yml", "--env-file", "env"],
      "ibex-real-e2e",
    ),
    ["compose", "-p", "ibex-real-e2e", "-f", "compose.yml", "--env-file", "env"],
  )
})

test("databaseIsStillStarting recognises a not-ready connection", () => {
  for (const message of [
    "dial tcp 127.0.0.1:5433: connect: connection refused",
    "connection reset by peer",
    "the database system is starting up",
    "could not connect to server",
  ]) {
    assert.equal(databaseIsStillStarting(message), true, message)
  }
})

test("databaseIsStillStarting does not treat a real SQL error as transient", () => {
  for (const message of ["syntax error at or near \"SELEC\"", "permission denied for table agents"]) {
    assert.equal(databaseIsStillStarting(message), false, message)
  }
})

test("isAuthServerCommandLine rejects the go run wrapper and accepts the binary", () => {
  assert.equal(
    isAuthServerCommandLine(
      "/snap/bin/go\u0000-C\u0000/repo\u0000run\u0000./services/auth/cmd/auth\u0000",
    ),
    false,
  )
  assert.equal(isAuthServerCommandLine("/tmp/go-build123/b001/exe/auth\u0000"), true)
  assert.equal(isAuthServerCommandLine(null), false)
})

test("resolveRedisPort pins one value for Compose and both clients", () => {
  assert.equal(resolveRedisPort({}), 6380)
  assert.equal(resolveRedisPort({ REDIS_PORT: "6400" }), 6400)
  assert.throws(() => resolveRedisPort({ REDIS_PORT: "nope" }), /REDIS_PORT/)
  assert.equal(composeEnvironment({ REDIS_PORT: "6400" }, 6400).REDIS_PORT, "6400")
})

test("composeEnvironment leaves an unused invalid REDIS_PORT untouched", () => {
  // The development profile passes no port, so an invalid value is never
  // validated. The nondev path resolves it explicitly and still rejects it.
  assert.equal(composeEnvironment({ REDIS_PORT: "not-a-port" }).REDIS_PORT, "not-a-port")
  assert.throws(() => resolveRedisPort({ REDIS_PORT: "not-a-port" }), /REDIS_PORT/)
})

// Simulate a Docker Compose front end of an exact version. `which docker`,
// `docker compose version`, `docker info` and every compose call resolve to the
// script.
function withFakeDocker(version, fn) {
  const bin = mkdtempSync(join(scratch, "fake-docker-"))
  const script = join(bin, "docker")
  writeFileSync(
    script,
    [
      "#!/bin/sh",
      'case "$1" in',
      "  compose)",
      '    case "$2" in',
      `      version) echo "${version}"; exit 0 ;;`,
      "    esac",
      "    ;;",
      "  info) exit 0 ;;",
      "esac",
      "exit 0",
      "",
    ].join("\n"),
  )
  chmodSync(script, 0o755)
  const previous = process.env.PATH
  process.env.PATH = `${bin}:${previous ?? ""}`
  try {
    return fn()
  } finally {
    process.env.PATH = previous
  }
}

function resolveAsDocker({ extraComposeFiles = [] } = {}) {
  return resolveComposeInvocation({
    environ: { IBEX_RUNTIME: "docker" },
    fail: (message) => {
      throw new Error(message)
    },
    composeFile: "compose.yml",
    composeEnvFile: "env",
    extraComposeFiles,
  })
}

test("the Compose floor gates only the invocation that carries the loopback override", () => {
  withFakeDocker("2.23.0", () => {
    // The development profile passes no override, so PostgreSQL starts on a
    // Compose version the repository already supported.
    const compose = resolveAsDocker()
    assert.equal(compose.program, "docker")
    const calls = []
    startComposeService({
      compose,
      service: "postgres",
      run: (program, args, options) => {
        calls.push(args.join(" "))
        const result = spawnSync(program, args, { ...options, encoding: "utf8" })
        if (result.status !== 0) throw new Error(`${program} exited ${result.status}`)
        return result.stdout ?? ""
      },
      cwd: scratch,
      env: { ...process.env },
      label: "compose up -d postgres",
      timeout: 30_000,
    })
    assert.equal(
      calls.some((call) => call.includes("up -d postgres")),
      true,
      "PostgreSQL was started without a version gate",
    )
    // The nondev Redis start carries the override, so the same front end is
    // refused before anything is started.
    assert.throws(
      () => resolveAsDocker({ extraComposeFiles: ["redis-loopback.override.yml"] }),
      (error) => error.message.includes("2.23.0") && error.message.includes("2.24.4"),
    )
  })
})

test("the loopback override requires Compose 2.24.4, not 2.24.0", () => {
  for (const version of ["2.24.0", "2.24.3"]) {
    withFakeDocker(version, () => {
      assert.throws(
        () => resolveAsDocker({ extraComposeFiles: ["redis-loopback.override.yml"] }),
        (error) => error.message.includes(version) && error.message.includes("2.24.4"),
        `${version} cannot apply !override`,
      )
    })
  }
  withFakeDocker("2.24.4", () => {
    const compose = resolveAsDocker({ extraComposeFiles: ["redis-loopback.override.yml"] })
    assert.equal(compose.program, "docker")
  })
})

test("startComposeService does not stop a service that was already running", () => {
  const calls = []
  const run = (_program, args) => {
    calls.push(args.join(" "))
    if (args.includes("up")) throw new Error("up failed")
  }
  assert.throws(
    () =>
      startComposeService({
        compose: fakeComposeScript("exit 0"),
        service: "postgres",
        run,
        cwd: scratch,
        env: {},
        label: "up",
        timeout: 1,
        alreadyRunning: true,
      }),
    /up failed/,
  )
  assert.equal(
    calls.some((call) => call.includes("stop")),
    false,
    "a service this run did not start was left alone",
  )
})

test("startComposeService stops only the service this run started", () => {
  const calls = []
  const run = (_program, args) => {
    calls.push(args.join(" "))
    if (args.includes("up")) throw new Error("up failed")
  }
  assert.throws(
    () =>
      startComposeService({
        compose: fakeComposeScript("exit 0"),
        service: "postgres",
        run,
        cwd: scratch,
        env: {},
        label: "up",
        timeout: 1,
        alreadyRunning: false,
      }),
    /up failed/,
  )
  assert.equal(
    calls.some((call) => call.includes("stop postgres")),
    true,
    "a service this run started is stopped",
  )
  assert.equal(
    calls.some((call) => call.includes("rm -f postgres")),
    true,
    "a container created by the failed start is removed, not only stopped",
  )
})

test("startComposeService never removes a stopped container it did not create", () => {
  const calls = []
  // `ps -a` sees the stopped container; the running-only lookup does not.
  const compose = fakeComposeScript(
    'case "$1" in ps) if [ "$2" = "-a" ]; then echo deadbeef1234; fi ;; esac\nexit 0',
  )
  const run = (_program, args) => {
    calls.push(args.join(" "))
    if (args.includes("up")) throw new Error("up failed")
  }
  assert.throws(
    () =>
      startComposeService({
        compose,
        service: "postgres",
        run,
        cwd: scratch,
        env: {},
        label: "up",
        timeout: 1,
        alreadyRunning: false,
      }),
    /up failed/,
  )
  assert.equal(
    calls.some((call) => call.includes("rm -f postgres")),
    false,
    "another run's stopped container is not removed",
  )
  assert.equal(
    calls.some((call) => call.includes("stop postgres")),
    true,
    "the start is rolled back to the state it found",
  )
})

test("startComposeService refuses to start when the all-container lookup is unknown", () => {
  assert.throws(
    () =>
      startComposeService({
        compose: fakeComposeScript("exit 7"),
        service: "postgres",
        run: () => {
          throw new Error("must not run")
        },
        cwd: scratch,
        env: {},
        label: "up",
        timeout: 1,
        alreadyRunning: false,
      }),
    /could not prove whether postgres exists/,
  )
})

let fakeComposeSequence = 0

// A compose stand-in that runs `body` as /bin/sh. The real lookup calls append
// `ps -q <service>` and the caller controls what the script prints or exits.
function fakeComposeScript(body) {
  fakeComposeSequence += 1
  const path = join(scratch, `fake-compose-${fakeComposeSequence}.sh`)
  writeFileSync(path, `#!/bin/sh\n${body}\n`)
  chmodSync(path, 0o755)
  return { program: path, prefix: [], inspect: [path] }
}

function fakeRun(program, args, options = {}) {
  const result = spawnSync(program, args, { encoding: "utf8", env: options.env ?? process.env })
  if (result.status !== 0) {
    throw new Error(`${options.label ?? program} exited ${result.status}`)
  }
  return result.stdout ?? ""
}

test("lookupComposeServiceContainer distinguishes found, empty and unknown", () => {
  const found = fakeComposeScript("echo deadbeef1234")
  assert.deepEqual(lookupComposeServiceContainer(found, "redis", { cwd: scratch, env: {} }), {
    state: "found",
    id: "deadbeef1234",
  })
  const empty = fakeComposeScript("exit 0")
  assert.deepEqual(lookupComposeServiceContainer(empty, "redis", { cwd: scratch, env: {} }), {
    state: "empty",
  })
  const failed = fakeComposeScript("exit 7")
  assert.equal(
    lookupComposeServiceContainer(failed, "redis", { cwd: scratch, env: {} }).state,
    "unknown",
  )
  const unparsable = fakeComposeScript("echo not-an-id")
  assert.equal(
    lookupComposeServiceContainer(unparsable, "redis", { cwd: scratch, env: {} }).state,
    "unknown",
  )
})

test("startComposeService refuses to start when the running state is unknown", () => {
  const compose = fakeComposeScript("exit 7")
  assert.throws(
    () =>
      startComposeService({
        compose,
        service: "postgres",
        run: fakeRun,
        cwd: scratch,
        env: {},
        label: "up",
        timeout: 1,
      }),
    /could not prove whether postgres exists/,
  )
})

test("stopAndRemoveComposeService does not claim removal when the lookup is unknown", async () => {
  const compose = fakeComposeScript('case "$1" in ps) exit 7;; esac\nexit 0')
  const result = await stopAndRemoveComposeService({
    compose,
    service: "redis",
    cwd: scratch,
    env: {},
    run: fakeRun,
  })
  assert.equal(result.stopped, true)
  assert.equal(result.removed, false, "an unknown lookup is not proof of removal")
})

test("assertRedisLoopback reads the container's network configuration", () => {
  const bindings = (host, hostPort) =>
    `printf '%s' '{"6379/tcp":[{"HostIp":"${host}","HostPort":"${hostPort}"}]}'`
  const loopback = fakeComposeScript("echo deadbeef1234")
  loopback.inspect = [fakeComposeScript(bindings("127.0.0.1", "6380")).program]
  const logs = []
  assertRedisLoopback({
    compose: loopback,
    port: 6380,
    cwd: scratch,
    env: {},
    fail: (message) => {
      throw new Error(message)
    },
    log: (message) => logs.push(message),
  })
  assert.match(logs.join("\n"), /loopback-only/)

  const exposed = fakeComposeScript("echo deadbeef1234")
  exposed.inspect = [fakeComposeScript(bindings("0.0.0.0", "6380")).program]
  assert.throws(
    () =>
      assertRedisLoopback({
        compose: exposed,
        port: 6380,
        cwd: scratch,
        env: {},
        fail: (message) => {
          throw new Error(message)
        },
        log: () => {},
      }),
    /not loopback-only/,
  )

  const unknown = fakeComposeScript("exit 7")
  assert.throws(
    () =>
      assertRedisLoopback({
        compose: unknown,
        port: 6380,
        cwd: scratch,
        env: {},
        fail: (message) => {
          throw new Error(message)
        },
        log: () => {},
      }),
    /container lookup is unknown/,
  )
})

test("startFixtureRedis keeps the marker when a failed start may leave a container", { skip: redisMarkerUnavailable }, async () => {
  const base = mkdtempSync(join(scratch, "redis-fail-keep-"))
  const markerPath = redisOwnerMarkerPath(base)
  const compose = fakeComposeScript(
    [
      'case "$1" in',
      "  ps)",
      '    if [ "$2" = "-a" ]; then',
      '      if [ -f "$SEEN_FILE" ]; then echo deadbeef1234; else : > "$SEEN_FILE"; fi',
      "    fi",
      "    ;;",
      "  up) exit 1 ;;",
      "esac",
      "exit 0",
    ].join("\n"),
  )
  try {
    await assert.rejects(
      startFixtureRedis({
        compose,
        redisPort: 6399,
        cwd: base,
        env: { ...process.env, SEEN_FILE: join(base, "seen") },
        run: fakeRun,
        log: () => {},
        fail: (message) => {
          throw new Error(message)
        },
        portIsListening: async () => false,
        isShuttingDown: () => false,
        owner: {
          markerPath,
          stateDirectory: base,
          launcherPid: process.pid,
          project: "ibex-real-e2e",
        },
      }),
      /compose up -d redis exited 1/,
    )
    assert.equal(existsSync(markerPath), true, "the marker is kept while a container may remain")
  } finally {
    rmSync(base, { recursive: true, force: true })
  }
})

test("startFixtureRedis removes the marker when the failed start left nothing", { skip: redisMarkerUnavailable }, async () => {
  const base = mkdtempSync(join(scratch, "redis-fail-empty-"))
  const markerPath = redisOwnerMarkerPath(base)
  const compose = fakeComposeScript('case "$1" in up) exit 1 ;; esac\nexit 0')
  try {
    await assert.rejects(
      startFixtureRedis({
        compose,
        redisPort: 6399,
        cwd: base,
        env: {},
        run: fakeRun,
        log: () => {},
        fail: (message) => {
          throw new Error(message)
        },
        portIsListening: async () => false,
        isShuttingDown: () => false,
        owner: {
          markerPath,
          stateDirectory: base,
          launcherPid: process.pid,
          project: "ibex-real-e2e",
        },
      }),
      /compose up -d redis exited 1/,
    )
    assert.equal(existsSync(markerPath), false, "an empty lookup proves nothing remains")
  } finally {
    rmSync(base, { recursive: true, force: true })
  }
})

test("claimLauncherMarker refuses a state directory whose launcher is alive", async () => {
  const directory = mkdtempSync(join(scratch, "launcher-live-"))
  const other = spawn("sleep", ["30"], { stdio: "ignore" })
  try {
    writeFileSync(
      launcherMarkerPath(directory),
      `${JSON.stringify({
        runId: "run-a",
        profile: "nondev",
        launcherPid: other.pid,
        launcherStartTime: processStartTime(other.pid),
      })}\n`,
    )
    const claim = claimLauncherMarker(directory, { runId: "run-b", profile: "nondev" })
    assert.equal(claim.claimed, false)
    assert.match(claim.refusal, /still running/)
    // The claim is profile-agnostic: a development launcher is blocked by the
    // live nondev marker before it can write server.crt into this directory.
    const development = claimLauncherMarker(directory, {
      runId: "run-c",
      profile: "development",
    })
    assert.equal(development.claimed, false)
    assert.match(development.refusal, /still running/)
  } finally {
    killQuietly(other.pid, "SIGKILL")
  }
})

test("a launcher reclaim refuses a marker that another launcher replaced", () => {
  const directory = mkdtempSync(join(scratch, "launcher-race-"))
  const path = launcherMarkerPath(directory)
  const dead = `${JSON.stringify({
    runId: "run-a",
    profile: "nondev",
    launcherPid: 2147483647,
    launcherStartTime: "1",
  })}\n`
  writeFileSync(path, dead)
  // Another launcher saw the same dead marker and replaced it with its own live
  // claim before this launcher acted. Deleting on the earlier read would erase
  // that fresh claim.
  const live = `${JSON.stringify({
    runId: "run-b",
    profile: "nondev",
    launcherPid: process.pid,
    launcherStartTime: processStartTime(process.pid),
  })}\n`
  writeFileSync(path, live)
  const result = deleteLauncherMarkerIfUnchanged(path, dead)
  assert.equal(result.removed, false)
  assert.match(result.refusal, /won the claim/)
  assert.equal(readFileSync(path, "utf8"), live, "the live claim was not deleted")
})

test("claimLauncherMarker reclaims a dead launcher's directory and refuses an unreadable one", () => {
  const directory = mkdtempSync(join(scratch, "launcher-dead-"))
  writeFileSync(
    launcherMarkerPath(directory),
    `${JSON.stringify({
      runId: "run-a",
      profile: "nondev",
      launcherPid: 2147483647,
      launcherStartTime: "1",
    })}\n`,
  )
  const claim = claimLauncherMarker(directory, { runId: "run-b", profile: "nondev" })
  assert.equal(claim.claimed, true)
  assert.equal(discardLauncherMarker(directory), true)

  const unreadable = mkdtempSync(join(scratch, "launcher-unreadable-"))
  writeFileSync(launcherMarkerPath(unreadable), "not json\n")
  const refused = claimLauncherMarker(unreadable, { runId: "run-c", profile: "nondev" })
  assert.equal(refused.claimed, false)
  assert.match(refused.refusal, /unreadable/)
})

test("a host without /proc claims on pid liveness and records a null start time", () => {
  const missingRoot = join(scratch, "no-such-proc-root")
  assert.deepEqual(processIdentity(process.pid, missingRoot), { startTime: null, pidOnly: true })
  const directory = mkdtempSync(join(scratch, "launcher-no-proc-"))
  const claim = claimLauncherMarker(directory, {
    runId: "run-macos",
    profile: "development",
    procRoot: missingRoot,
  })
  assert.equal(claim.claimed, true, claim.refusal)
  const marker = JSON.parse(readFileSync(launcherMarkerPath(directory), "utf8"))
  assert.equal(marker.launcherStartTime, null)
  // The null start time is valid, and teardown removes the marker on the same
  // pid-only identity path.
  assert.equal(discardLauncherMarker(directory, { startTime: null }), true)
})

test("a null-start-time marker naming a live or dead pid is refused or reclaimed", () => {
  const other = spawn("sleep", ["30"], { stdio: "ignore" })
  const live = mkdtempSync(join(scratch, "launcher-no-proc-live-"))
  try {
    writeFileSync(
      launcherMarkerPath(live),
      `${JSON.stringify({
        runId: "run-a",
        profile: "nondev",
        launcherPid: other.pid,
        launcherStartTime: null,
      })}\n`,
    )
    const claim = claimLauncherMarker(live, { runId: "run-b", profile: "development" })
    assert.equal(claim.claimed, false)
    assert.match(claim.refusal, /still running/)
  } finally {
    killQuietly(other.pid, "SIGKILL")
  }

  const dead = mkdtempSync(join(scratch, "launcher-no-proc-dead-"))
  writeFileSync(
    launcherMarkerPath(dead),
    `${JSON.stringify({
      runId: "run-a",
      profile: "nondev",
      launcherPid: 2147483647,
      launcherStartTime: null,
    })}\n`,
  )
  assert.equal(claimLauncherMarker(dead, { runId: "run-b", profile: "development" }).claimed, true)
})

test("discardLauncherMarker never throws when the state directory or marker is absent", () => {
  // Teardown runs after a startup failure that happened before the state
  // directory existed; a throw here would mask the original error.
  assert.equal(discardLauncherMarker(undefined), false)
  assert.equal(discardLauncherMarker(""), false)
  assert.equal(discardLauncherMarker(join(scratch, "launcher-absent-dir")), false)
})

test("stopChildRecords does not signal a pid recycled by another process", { skip: procUnavailable }, async () => {
  const child = spawn("sleep", ["30"], { stdio: "ignore" })
  const startTime = processStartTime(child.pid)
  const signals = []
  const originalKill = process.kill
  process.kill = (pid, signal) => {
    signals.push([pid, signal])
    return originalKill.call(process, pid, signal)
  }
  try {
    const record = {
      child: { pid: child.pid, exitCode: 0, signalCode: null },
      startTime: String(Number(startTime) + 1),
    }
    await stopChildRecords([record])
    assert.equal(
      signals.filter(([pid]) => pid === child.pid || pid === -child.pid).length,
      0,
      "no signal was attempted for the recycled pid",
    )
    assert.equal(processStartTime(child.pid), startTime, "the live unrelated process was not signalled")
    assert.deepEqual(signals, [], "no process.kill was attempted for the recycled pid")
  } finally {
    process.kill = originalKill
    killQuietly(child.pid, "SIGKILL")
  }
})

test("redact strips a 64-hex secret and leaves shorter and longer runs alone", () => {
  assert.equal(redact(`token=${"a".repeat(64)}`), "token=<redacted hex64>")
  assert.equal(redact(`short ${"b".repeat(63)}`), `short ${"b".repeat(63)}`)
  assert.equal(redact(`long ${"c".repeat(65)}`), `long ${"c".repeat(65)}`)
})

test("redact still strips JWTs and PATs after the hex rule", () => {
  assert.match(redact("eyJhbGciOiJSUzI1NiJ9.eyJvcmciOiJhIn0.c2ln"), /<redacted JWT>/)
  assert.match(redact(`ibex_pat_${"d".repeat(64)}`), /<redacted PAT>/)
})

test("nondev Auth enables TOTP with a per-run 32-byte credentials master key and no static tokens", () => {
  const masterKey = Buffer.alloc(32, 7).toString("base64")
  const env = buildNonDevAuthEnv({
    environ: {
      PATH: "/bin",
      IBEX_AUTH_ISSUE_TOKEN: "ambient-issue",
      IBEX_AUTH_LIFECYCLE_TOKEN: "ambient-lifecycle",
    },
    authDsn: "postgres://ibex_auth@db/ibex",
    authPort: 8081,
    authGrpcPort: 9091,
    redisUrl: "redis://127.0.0.1:6380/0",
    sessionPrivateKeyFile: "/state/session-signing.key",
    policySigningKeyFile: "/state/policy-signing.key",
    grpcCertFile: "/state/grpc-server.crt",
    grpcKeyFile: "/state/grpc-server.key",
    credentialsMasterKey: masterKey,
  })
  assert.equal(env.IBEX_ENV, "staging")
  assert.equal(env.IBEX_AUTH_TOTP_ENABLED, "true")
  assert.equal(env.IBEX_CREDENTIALS_MASTER_KEY, masterKey)
  assert.equal(env.IBEX_CREDENTIALS_MASTER_KEY_ID, "v1")
  assert.equal(env.REDIS_URL, "redis://127.0.0.1:6380/0")
  assert.equal("IBEX_AUTH_ISSUE_TOKEN" in env, false)
  assert.equal("IBEX_AUTH_LIFECYCLE_TOKEN" in env, false)
})

test("nondev API never inherits the TOTP master key, TOTP flag, or a DSN from the launcher", () => {
  const credentialsJson = apiAuthCredentialsJson(
    [{ key: "alpha", orgId: "11111111-1111-4111-8111-111111111111" }],
    generateTenantAuthCredentials([{ key: "alpha" }]),
  )
  const env = buildNonDevApiEnv({
    environ: {
      PATH: "/bin",
      IBEX_REAL_DSN: "postgres://ibex:ibex@127.0.0.1:5433/ibex_test",
      POSTGRES_DSN: "postgres://ibex:ibex@127.0.0.1:5433/ibex_test",
      IBEX_CREDENTIALS_MASTER_KEY: Buffer.alloc(32, 9).toString("base64"),
      IBEX_CREDENTIALS_MASTER_KEY_ID: "v1",
      IBEX_AUTH_TOTP_ENABLED: "true",
      IBEX_AUTH_ISSUE_TOKEN: "ambient-issue",
      IBEX_AUTH_LIFECYCLE_TOKEN: "ambient-lifecycle",
    },
    runtimeDatabaseUrl: "postgresql+asyncpg://ibex_runtime@db/ibex",
    authGrpcPort: 9091,
    tlsCert: "/state/server.crt",
    authCredentialsJson: credentialsJson,
    operatorCursorSecret: "cursor-secret",
    dashboardCsrfSecret: "csrf-secret",
    sessionPublicKeyFile: "/state/session-signing.pub",
    baseUrl: "https://127.0.0.1:3284",
    redisUrl: "redis://127.0.0.1:6380/0",
  })
  assert.equal("IBEX_CREDENTIALS_MASTER_KEY" in env, false)
  assert.equal("IBEX_CREDENTIALS_MASTER_KEY_ID" in env, false)
  assert.equal("IBEX_AUTH_TOTP_ENABLED" in env, false)
  assert.equal("IBEX_REAL_DSN" in env, false)
  assert.equal("POSTGRES_DSN" in env, false)
  assert.equal("IBEX_AUTH_ISSUE_TOKEN" in env, false)
  assert.equal("IBEX_AUTH_LIFECYCLE_TOKEN" in env, false)
  assert.equal(env.IBEX_API_AUTH_CREDENTIALS, credentialsJson)
  assert.equal(env.IBEX_ENV, "staging")
  assert.equal(env.IBEX_API_DATABASE_URL, "postgresql+asyncpg://ibex_runtime@db/ibex")
})

test("nondev API refuses an empty per-org Auth credential map", () => {
  for (const authCredentialsJson of ["", "   ", undefined]) {
    assert.throws(
      () =>
        buildNonDevApiEnv({
          environ: { PATH: "/bin" },
          runtimeDatabaseUrl: "postgresql+asyncpg://ibex_runtime@db/ibex",
          authGrpcPort: 9091,
          tlsCert: "/state/server.crt",
          authCredentialsJson,
          operatorCursorSecret: "cursor-secret",
          dashboardCsrfSecret: "csrf-secret",
          sessionPublicKeyFile: "/state/session-signing.pub",
          baseUrl: "https://127.0.0.1:3284",
          redisUrl: "redis://127.0.0.1:6380/0",
        }),
      /IBEX_API_AUTH_CREDENTIALS/,
    )
  }
})

test("generateTenantAuthCredentials mints a distinct 32-byte hex pair per tenant and purpose", () => {
  const tenants = [{ key: "alpha" }, { key: "beta" }]
  const credentials = generateTenantAuthCredentials(tenants)
  assert.deepEqual(Object.keys(credentials), ["alpha", "beta"])
  const values = []
  for (const key of ["alpha", "beta"]) {
    assert.deepEqual(Object.keys(credentials[key]), ["issueToken", "lifecycleToken"])
    for (const token of [credentials[key].issueToken, credentials[key].lifecycleToken]) {
      assert.match(token, /^[0-9a-f]{64}$/)
      values.push(token)
    }
  }
  assert.equal(new Set(values).size, 4, "no token is shared across tenants or purposes")
})

test("writeTenantLifecycleTokenFiles writes one 0600 lifecycle.<key>.token per tenant", () => {
  const directory = mkdtempSync(join(scratch, "lifecycle-tokens-"))
  const tenants = [{ key: "alpha" }, { key: "beta" }]
  const credentials = generateTenantAuthCredentials(tenants)
  writeTenantLifecycleTokenFiles(directory, tenants, credentials)
  assert.equal(existsSync(join(directory, "lifecycle.token")), false)
  for (const tenant of tenants) {
    const file = join(directory, `lifecycle.${tenant.key}.token`)
    assert.equal(readFileSync(file, "utf8"), `${credentials[tenant.key].lifecycleToken}\n`)
    assert.equal(statSync(file).mode & 0o777, 0o600)
  }
  assert.notEqual(
    readFileSync(join(directory, "lifecycle.alpha.token"), "utf8"),
    readFileSync(join(directory, "lifecycle.beta.token"), "utf8"),
  )
})

test("writeTenantLifecycleTokenFiles refuses an unsafe key or missing token without echoing secrets", () => {
  const directory = mkdtempSync(join(scratch, "lifecycle-tokens-bad-"))
  const secret = "s".repeat(64)
  assert.throws(
    () =>
      writeTenantLifecycleTokenFiles(directory, [{ key: "../alpha" }], {
        "../alpha": { lifecycleToken: secret },
      }),
    /safe key/,
  )
  assert.throws(
    () =>
      writeTenantLifecycleTokenFiles(directory, [{ key: "alpha" }], {
        beta: { lifecycleToken: secret },
      }),
    (error) => /no lifecycle token/.test(error.message) && !error.message.includes(secret),
  )
})

test("apiAuthCredentialsJson renders per-org entries and refuses malformed input without echoing secrets", () => {
  const tenants = [
    { key: "alpha", orgId: "11111111-1111-4111-8111-111111111111" },
    { key: "beta", orgId: "22222222-2222-4222-8222-222222222222" },
  ]
  const credentials = generateTenantAuthCredentials(tenants)
  const entries = JSON.parse(apiAuthCredentialsJson(tenants, credentials))
  assert.deepEqual(entries, [
    {
      org_id: tenants[0].orgId,
      lifecycle_token: credentials.alpha.lifecycleToken,
      issue_token: credentials.alpha.issueToken,
    },
    {
      org_id: tenants[1].orgId,
      lifecycle_token: credentials.beta.lifecycleToken,
      issue_token: credentials.beta.issueToken,
    },
  ])

  const secret = "s".repeat(64)
  const cases = [
    [
      [{ key: "alpha" }],
      { alpha: { issueToken: secret, lifecycleToken: "l".repeat(64) } },
      /no org_id/,
    ],
    [tenants, { alpha: credentials.alpha, beta: credentials.alpha }, /not distinct/],
    [tenants, { alpha: { issueToken: secret, lifecycleToken: secret }, beta: credentials.beta }, /must differ/],
    [tenants, { alpha: { issueToken: secret, lifecycleToken: "" }, beta: credentials.beta }, /both lifecycle and issue/],
  ]
  for (const [inputTenants, inputCredentials, pattern] of cases) {
    assert.throws(
      () => apiAuthCredentialsJson(inputTenants, inputCredentials),
      (error) => pattern.test(error.message) && !error.message.includes(secret),
    )
  }
  assert.throws(
    () => apiAuthCredentialsJson(tenants, { alpha: { issueToken: secret, lifecycleToken: "l".repeat(64) } }),
    (error) => /has no Auth service credential pair/.test(error.message) && !error.message.includes(secret),
  )
})

function bootstrapTenantFixture(patFile) {
  return {
    key: "alpha",
    name: "Alpha Real Stack",
    slug: "alpha-test",
    email: "alpha@example.com",
    userName: "Alpha Owner",
    agentName: "Alpha Agent",
    agentSlug: "alpha-agent",
    patName: "Alpha PAT",
    patFile,
  }
}

function bootstrapOptions(envs, tenant, auth) {
  return {
    run: (_program, _args, options) => {
      envs.push(options.env)
      writeFileSync(tenant.patFile, "ibex_pat_fake\n")
      return [
        "Organization: 11111111-1111-4111-8111-111111111111",
        "Owner user: 22222222-2222-4222-8222-222222222222",
        "Agent: 33333333-3333-4333-8333-333333333333",
      ].join("\n")
    },
    fail: (message) => {
      throw new Error(message)
    },
    log: () => {},
    repoRoot: scratch,
    auth,
  }
}

function withEnv(overrides, fn) {
  const saved = {}
  for (const [key, value] of Object.entries(overrides)) {
    saved[key] = process.env[key]
    process.env[key] = value
  }
  try {
    fn()
  } finally {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key]
      else process.env[key] = value
    }
  }
}

test("bootstrapTenant passes a distinct nondev service token pair to the bootstrap env", () => {
  const tenant = bootstrapTenantFixture(join(scratch, "alpha-nondev.pat"))
  const envs = []
  bootstrapTenant(
    tenant,
    "postgres://ibex_bootstrap@127.0.0.1:5433/ibex",
    bootstrapOptions(envs, tenant, {
      issueToken: "issue-token-value",
      lifecycleToken: "lifecycle-token-value",
    }),
  )
  assert.equal(envs.length, 1)
  assert.equal(envs[0].IBEX_AUTH_ISSUE_TOKEN, "issue-token-value")
  assert.equal(envs[0].IBEX_AUTH_LIFECYCLE_TOKEN, "lifecycle-token-value")
  assert.notEqual(envs[0].IBEX_AUTH_ISSUE_TOKEN, envs[0].IBEX_AUTH_LIFECYCLE_TOKEN)
})

test("bootstrapTenant omits both auth tokens in development and drops ambient ones", () => {
  withEnv(
    { IBEX_AUTH_ISSUE_TOKEN: "ambient-issue", IBEX_AUTH_LIFECYCLE_TOKEN: "ambient-lifecycle" },
    () => {
      const tenant = bootstrapTenantFixture(join(scratch, "alpha-development.pat"))
      const envs = []
      bootstrapTenant(
        tenant,
        "postgres://ibex_bootstrap@127.0.0.1:5433/ibex",
        bootstrapOptions(envs, tenant, { issueToken: "", lifecycleToken: "" }),
      )
      assert.equal(envs.length, 1)
      assert.equal("IBEX_AUTH_ISSUE_TOKEN" in envs[0], false)
      assert.equal("IBEX_AUTH_LIFECYCLE_TOKEN" in envs[0], false)
    },
  )
})

test("bootstrapTenant fails fast when the auth token pair is incomplete or not distinct", () => {
  for (const auth of [
    { issueToken: "issue-token", lifecycleToken: "" },
    { issueToken: "", lifecycleToken: "lifecycle-token" },
    { issueToken: "same-token", lifecycleToken: "same-token" },
  ]) {
    let spawned = false
    const tenant = bootstrapTenantFixture(join(scratch, "unused.pat"))
    assert.throws(
      () =>
        bootstrapTenant(tenant, "postgres://ibex_bootstrap@127.0.0.1:5433/ibex", {
          run: () => {
            spawned = true
            return ""
          },
          fail: (message) => {
            throw new Error(message)
          },
          log: () => {},
          repoRoot: scratch,
          auth,
        }),
      /must (be set together|differ)/,
    )
    assert.equal(spawned, false)
  }
})
