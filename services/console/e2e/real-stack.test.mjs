import test, { after } from "node:test"
import assert from "node:assert/strict"
import { spawn, spawnSync } from "node:child_process"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import {
  STATE_DIR_MARKER,
  authFreezeMarkerPath,
  claimStateDir,
  clearFrozenAuthAfterStop,
  composeEnvironment,
  databaseIsStillStarting,
  discardFrozenAuthMarker,
  discardRedisOwnerMarker,
  isAuthServerCommandLine,
  parseDsnHost,
  processStartTime,
  readRedisOwnerMarker,
  redact,
  redisOwnerMarkerPath,
  redisOwnerStillRunning,
  resolveRedisPort,
  resumeFrozenAuth,
  resumeFrozenAuthForShutdown,
  stopChildRecords,
  waitForProcessGone,
  writeRedisOwnerMarker,
} from "./real-stack.mjs"
import {
  claimLauncherMarker,
  deleteLauncherMarkerIfUnchanged,
  discardLauncherMarker,
  launcherMarkerPath,
  readStateFile,
  stateFilePath,
  writeState,
} from "./real-stack-state.mjs"
import {
  assertRedisLoopback,
  composeInvocationPrefix,
  lookupComposeServiceContainer,
  redisOwnershipRefusal,
  resolveComposeInvocation,
  startComposeService,
  startFixtureRedis,
  stopAndRemoveComposeService,
} from "./real-stack-compose.mjs"

const scratch = mkdtempSync(join(tmpdir(), "ibex-real-stack-unit-"))
after(() => rmSync(scratch, { recursive: true, force: true }))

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

test("claimStateDir creates and owns a directory when none is supplied", () => {
  const claimed = claimStateDir(undefined, scratch)
  assert.equal(claimed.owned, true)
  assert.equal(existsSync(join(claimed.dir, STATE_DIR_MARKER)), true)
  assert.equal(claimed.dir.startsWith(scratch), true)
})

test("claimStateDir creates and owns a supplied directory that does not exist yet", () => {
  const target = join(scratch, "nested", "absent")
  const claimed = claimStateDir(target)
  assert.equal(claimed.dir, target)
  assert.equal(claimed.owned, true)
  assert.equal(existsSync(join(target, STATE_DIR_MARKER)), true)
})

test("claimStateDir never claims a pre-existing directory without the marker", () => {
  const target = join(scratch, "caller-owned")
  mkdirSync(target, { recursive: true })
  const keep = join(target, "keep.txt")
  writeFileSync(keep, "leave me alone\n")
  const claimed = claimStateDir(target)
  assert.equal(claimed.dir, target)
  assert.equal(claimed.owned, false)
  assert.equal(existsSync(join(target, STATE_DIR_MARKER)), false)
  assert.equal(readFileSync(keep, "utf8"), "leave me alone\n")
})

test("claimStateDir adopts a supplied directory that carries its marker", () => {
  const target = join(scratch, "fixture-owned")
  mkdirSync(target, { recursive: true })
  writeFileSync(join(target, STATE_DIR_MARKER), `${STATE_DIR_MARKER}\n`)
  const claimed = claimStateDir(target)
  assert.equal(claimed.owned, true)
})

test("claimStateDir does not adopt a directory with a foreign marker value", () => {
  const target = join(scratch, "foreign-marker")
  mkdirSync(target, { recursive: true })
  writeFileSync(join(target, STATE_DIR_MARKER), "someone-else\n")
  assert.equal(claimStateDir(target).owned, false)
})

function stateTenant(directory, key) {
  return {
    key,
    name: `Tenant ${key}`,
    slug: `tenant-${key}`,
    orgId: `org-${key}`,
    userId: `user-${key}`,
    agentId: `agent-${key}`,
    agentName: `Agent ${key}`,
    agentSlug: `agent-${key}`,
    memoryId: `memory-${key}`,
    sessionId: `session-${key}`,
    sessionExternalId: `external-${key}`,
    patFile: join(directory, `${key}.pat`),
  }
}

test("writeState publishes the run id, ports, orgs and 0600 PAT paths", () => {
  const directory = mkdtempSync(join(scratch, "state-dev-"))
  const file = stateFilePath(directory)
  writeState(file, {
    runId: "run-dev",
    baseURL: "https://127.0.0.1:3284",
    apiOrigin: "https://127.0.0.1:8010",
    profile: "development",
    authPid: null,
    tenants: [stateTenant(directory, "alpha")],
  })
  const state = readStateFile(directory)
  assert.equal(state.runId, "run-dev")
  assert.equal(state.baseURL, "https://127.0.0.1:3284")
  assert.equal(state.apiOrigin, "https://127.0.0.1:8010")
  assert.equal(state.tenants[0].orgId, "org-alpha")
  assert.equal(state.tenants[0].patFile, join(directory, "alpha.pat"))
  // The PAT file path is published; the token itself is never copied here.
  assert.equal(JSON.stringify(state).includes("ibex_pat_"), false)
  // The development profile publishes none of the nondev-only fields.
  assert.equal("profile" in state, false)
  assert.equal("launcherPid" in state, false)
  assert.equal(statSync(file).mode & 0o777, 0o600)
})

test("writeState adds the launcher ownership fields for the nondev profile", () => {
  const directory = mkdtempSync(join(scratch, "state-nondev-"))
  writeState(stateFilePath(directory), {
    runId: "run-nondev",
    baseURL: "https://127.0.0.1:3284",
    apiOrigin: "https://127.0.0.1:8010",
    profile: "nondev",
    authPid: 4242,
    tenants: [],
  })
  const state = readStateFile(directory)
  assert.equal(state.profile, "nondev")
  assert.equal(state.environment, "staging")
  assert.equal(state.authPid, 4242)
  assert.equal(state.launcherPid, process.pid)
  assert.equal(state.launcherStartTime, processStartTime(process.pid))
})

test("readStateFile refuses a missing state file and a missing directory", () => {
  const directory = mkdtempSync(join(scratch, "state-absent-"))
  assert.throws(() => readStateFile(directory), /did not publish/)
  assert.throws(() => readStateFile(undefined), /IBEX_REAL_STATE_DIR is not set/)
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

function processState(pid) {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8")
    const close = stat.lastIndexOf(")")
    return stat.slice(close + 2, close + 3)
  } catch {
    return null
  }
}

async function waitForNotStopped(pid, timeoutMs = 5_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    const state = processState(pid)
    if (state !== null && state !== "T") return state
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  throw new Error(`pid ${pid} stayed stopped past ${timeoutMs} ms`)
}

// SIGSTOP is queued, not applied synchronously. Poll for state `T` before a test
// writes a marker for the pid, so a resume cannot race the stop and read a stale
// state.
async function waitForStopped(pid, timeoutMs = 5_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (processState(pid) === "T") return
    await new Promise((resolve) => setTimeout(resolve, 25))
  }
  throw new Error(`pid ${pid} did not reach the stopped state within ${timeoutMs} ms`)
}

// `argv0` puts "auth" in /proc/<pid>/cmdline, the third check the launcher
// applies. A bare `sleep 30` would be rejected as "not the Auth binary".
function spawnFrozenAuth() {
  const child = spawn("sleep", ["30"], { stdio: "ignore", argv0: "/tmp/ibex-e2e-proof/auth" })
  process.kill(child.pid, "SIGSTOP")
  return child
}

function freezeMarker(pid, overrides = {}) {
  const marker = {
    pid,
    startTime: processStartTime(pid),
    stateDir: scratch,
    at: new Date().toISOString(),
    ...overrides,
  }
  return `${JSON.stringify(marker)}\n`
}

function captureLog(run) {
  const lines = []
  const original = console.log
  console.log = (line) => lines.push(String(line))
  try {
    run()
  } finally {
    console.log = original
  }
  return lines.join("\n")
}

function killQuietly(pid, signal) {
  try {
    process.kill(pid, signal)
  } catch {
    // already gone
  }
}

test("resumeFrozenAuth SIGCONTs a frozen Auth whose pid, start time and command line match", async () => {
  const child = spawnFrozenAuth()
  const marker = join(scratch, "auth-frozen-match.json")
  try {
    await waitForStopped(child.pid)
    writeFileSync(marker, freezeMarker(child.pid))
    const output = captureLog(() => resumeFrozenAuth(marker))
    assert.match(output, new RegExp(`resumed a previous run's frozen Auth pid ${child.pid}`))
    assert.equal(existsSync(marker), false)
    assert.notEqual(await waitForNotStopped(child.pid), "T")
  } finally {
    killQuietly(child.pid, "SIGKILL")
  }
})

test("resumeFrozenAuth rejects a stale start time, signals nothing and deletes the marker", async () => {
  const child = spawnFrozenAuth()
  const marker = join(scratch, "auth-frozen-stale.json")
  try {
    await waitForStopped(child.pid)
    const recorded = Number(processStartTime(child.pid))
    writeFileSync(marker, freezeMarker(child.pid, { startTime: String(recorded + 1) }))
    const output = captureLog(() => resumeFrozenAuth(marker))
    assert.match(output, /freeze marker rejected \(pid \d+ was recycled/)
    assert.equal(existsSync(marker), false)
    // A SIGCONT would land within a scheduler tick; the process must stay stopped.
    await new Promise((resolvePromise) => setTimeout(resolvePromise, 200))
    assert.equal(processState(child.pid), "T")
  } finally {
    killQuietly(child.pid, "SIGCONT")
    killQuietly(child.pid, "SIGKILL")
  }
})

test("resumeFrozenAuth tolerates a marker whose process is already gone", () => {
  const marker = join(scratch, "auth-frozen-gone.json")
  writeFileSync(
    marker,
    JSON.stringify({ pid: 2147483647, startTime: "1", stateDir: scratch, at: "never" }),
  )
  const output = captureLog(() => resumeFrozenAuth(marker))
  assert.match(output, /freeze marker rejected \(pid 2147483647 no longer exists\)/)
  assert.equal(existsSync(marker), false)
})

test("resumeFrozenAuth rejects a bare legacy pid marker without signalling", () => {
  // The retired format was a bare pid. It parses as JSON but carries no start
  // time, so it is rejected rather than trusted.
  const marker = join(scratch, "auth-frozen-legacy.json")
  writeFileSync(marker, "12345\n")
  const output = captureLog(() => resumeFrozenAuth(marker))
  assert.match(output, /freeze marker rejected \(the marker carries no usable pid\)/)
  assert.equal(existsSync(marker), false)
})

test("resumeFrozenAuth deletes an unparsable marker without signalling", () => {
  const marker = join(scratch, "auth-frozen-garbage.json")
  writeFileSync(marker, "not json\n")
  const output = captureLog(() => resumeFrozenAuth(marker))
  assert.match(output, /unreadable freeze marker/)
  assert.equal(existsSync(marker), false)
})

test("discardFrozenAuthMarker removes this run's marker and leaves another run's alone", () => {
  const base = join(scratch, "discard")
  mkdirSync(base, { recursive: true })
  const marker = authFreezeMarkerPath(base)

  writeFileSync(marker, freezeMarker(process.pid))
  assert.equal(discardFrozenAuthMarker(scratch, base), true)
  assert.equal(existsSync(marker), false)

  writeFileSync(marker, freezeMarker(process.pid, { stateDir: "/some/other/run" }))
  const output = captureLog(() => assert.equal(discardFrozenAuthMarker(scratch, base), false))
  assert.match(output, /leaving a freeze marker owned by another run's state directory/)
  assert.equal(existsSync(marker), true)
  rmSync(marker, { force: true })
})

test("resumeFrozenAuth leaves a marker owned by a still-running launcher", async () => {
  const child = spawnFrozenAuth()
  const marker = join(scratch, "auth-frozen-live-launcher.json")
  try {
    await waitForStopped(child.pid)
    writeFileSync(
      marker,
      freezeMarker(child.pid, {
        launcherPid: process.pid,
        launcherStartTime: processStartTime(process.pid),
      }),
    )
    const output = captureLog(() => resumeFrozenAuth(marker))
    assert.match(output, /which is still running/)
    assert.equal(existsSync(marker), true)
    await new Promise((resolve) => setTimeout(resolve, 200))
    assert.equal(processState(child.pid), "T")
  } finally {
    killQuietly(child.pid, "SIGCONT")
    killQuietly(child.pid, "SIGKILL")
    rmSync(marker, { force: true })
  }
})

// Starts a detached bash group whose grandchild is `sleep` with an argv0 that
// looks like the Auth binary, stops the grandchild, and returns both pids. The
// leader can then exit while the stopped member stays in the same group, which
// is the `go run` shape teardown has to survive.
async function spawnGroupWithFrozenMember() {
  const group = spawn(
    "bash",
    ["-c", 'bash -c "exec -a /tmp/ibex-e2e-proof/auth sleep 30" & echo $!; wait'],
    { detached: true, stdio: ["ignore", "pipe", "ignore"] },
  )
  const pid = await new Promise((resolve, reject) => {
    let buffer = ""
    group.stdout.setEncoding("utf8")
    group.stdout.on("data", (chunk) => {
      buffer += chunk
      const line = buffer.split("\n")[0]?.trim()
      if (line) resolve(Number(line))
    })
    group.once("error", reject)
  })
  // `$!` is the inner bash pid before it execs the sleep. Wait for the exec so
  // the stopped process is the one with the Auth argv0, not the shell.
  const deadline = Date.now() + 5_000
  for (;;) {
    try {
      if (readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\u0000")[0]?.endsWith("/auth")) break
    } catch {
      // not visible yet
    }
    if (Date.now() >= deadline) throw new Error(`pid ${pid} never exec'd the Auth argv0`)
    await new Promise((resolve) => setTimeout(resolve, 10))
  }
  process.kill(pid, "SIGSTOP")
  await waitForStopped(pid)
  return { group, pid }
}

test("resumeFrozenAuthForShutdown leaves a marker owned by another live launcher", async () => {
  const child = spawnFrozenAuth()
  const otherLauncher = spawn("sleep", ["30"], { stdio: "ignore" })
  const base = join(scratch, "shutdown-live-launcher")
  mkdirSync(base, { recursive: true })
  const marker = authFreezeMarkerPath(base)
  try {
    await waitForStopped(child.pid)
    writeFileSync(
      marker,
      freezeMarker(child.pid, {
        stateDir: scratch,
        launcherPid: otherLauncher.pid,
        launcherStartTime: processStartTime(otherLauncher.pid),
      }),
    )
    const output = captureLog(() => {
      assert.equal(resumeFrozenAuthForShutdown(scratch, base), null)
    })
    assert.match(output, /which is still running/)
    assert.equal(existsSync(marker), true)
    await new Promise((resolve) => setTimeout(resolve, 200))
    assert.equal(processState(child.pid), "T", "the other launcher's Auth stayed frozen")
  } finally {
    killQuietly(child.pid, "SIGCONT")
    killQuietly(child.pid, "SIGKILL")
    killQuietly(otherLauncher.pid, "SIGKILL")
    rmSync(marker, { force: true })
  }
})

test("teardown SIGKILLs a suspended Auth after the group leader has exited", async () => {
  const { group, pid } = await spawnGroupWithFrozenMember()
  const base = join(scratch, "teardown")
  const stateDirectory = join(base, "state")
  mkdirSync(stateDirectory, { recursive: true })
  const marker = authFreezeMarkerPath(base)
  const memberStartTime = processStartTime(pid)
  const groupStartTime = processStartTime(group.pid)
  try {
    writeFileSync(
      marker,
      `${JSON.stringify({ pid, startTime: memberStartTime, stateDir: stateDirectory })}\n`,
    )
    // Emulate `go run` exiting first: the stopped Auth is left in the group.
    process.kill(group.pid, "SIGKILL")
    const exitDeadline = Date.now() + 5_000
    while (group.exitCode === null && group.signalCode === null && Date.now() < exitDeadline) {
      await new Promise((resolve) => setTimeout(resolve, 25))
    }
    assert.ok(
      group.exitCode !== null || group.signalCode !== null,
      "the group leader exited",
    )

    // The shutdown order: SIGCONT before stopping, then SIGKILL the group, then
    // delete the marker only once the recorded pid is gone.
    const frozen = resumeFrozenAuthForShutdown(stateDirectory, base)
    assert.equal(frozen?.pid, pid)
    // Suspend it again: SIGTERM must not be able to end it, so only the final
    // SIGKILL can remove the member.
    process.kill(pid, "SIGSTOP")
    await waitForStopped(pid)
    await stopChildRecords([{ child: group, startTime: groupStartTime }])
    const removed = await clearFrozenAuthAfterStop(frozen, stateDirectory, base, 8_000)

    assert.equal(removed, true, "the marker was removed")
    assert.equal(
      await waitForProcessGone(pid, memberStartTime, 8_000),
      true,
      "the frozen Auth pid was reaped after SIGKILL",
    )
    assert.equal(existsSync(marker), false)
  } finally {
    killQuietly(pid, "SIGCONT")
    killQuietly(pid, "SIGKILL")
    killQuietly(group.pid, "SIGKILL")
    rmSync(marker, { force: true })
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

test("redis owner marker refuses a container owned by a live launcher", () => {
  const markerPath = redisOwnerMarkerPath(scratch)
  try {
    writeRedisOwnerMarker({
      markerPath,
      stateDir: join(scratch, "run-a"),
      project: "ibex-real-e2e",
      pid: process.pid,
    })
    const markerState = readRedisOwnerMarker(markerPath)
    assert.equal(markerState.state, "valid")
    assert.equal(redisOwnerStillRunning(markerState.marker), true)
    assert.match(redisOwnershipRefusal(markerState, process.pid + 1), /still running/)
    assert.equal(redisOwnershipRefusal(markerState, process.pid), null)
    assert.equal(
      discardRedisOwnerMarker({
        markerPath,
        stateDir: join(scratch, "run-b"),
        pid: process.pid + 1,
      }),
      false,
      "another launcher's marker is left in place",
    )
    assert.equal(existsSync(markerPath), true)
    assert.equal(
      discardRedisOwnerMarker({ markerPath, stateDir: join(scratch, "run-a"), pid: process.pid }),
      true,
    )
  } finally {
    rmSync(markerPath, { force: true })
  }

  const deadPath = redisOwnerMarkerPath(join(scratch, "dead"))
  mkdirSync(join(scratch, "dead"), { recursive: true })
  try {
    // A dead owner still has a recorded start time; a marker without one is
    // invalid, not dead, and is handled by the shape test below.
    writeFileSync(
      deadPath,
      `${JSON.stringify({
        project: "ibex-real-e2e",
        stateDir: join(scratch, "run-dead"),
        launcherPid: 2147483647,
        launcherStartTime: "1",
      })}\n`,
      { mode: 0o600 },
    )
    assert.equal(redisOwnershipRefusal(readRedisOwnerMarker(deadPath), process.pid), null)
  } finally {
    rmSync(deadPath, { force: true })
  }
})

test("writeRedisOwnerMarker claims atomically and refuses a second claim", () => {
  const base = mkdtempSync(join(scratch, "redis-atomic-"))
  const markerPath = redisOwnerMarkerPath(base)
  writeRedisOwnerMarker({
    markerPath,
    stateDir: base,
    project: "ibex-real-e2e",
    pid: process.pid,
  })
  assert.throws(
    () =>
      writeRedisOwnerMarker({
        markerPath,
        stateDir: base,
        project: "ibex-real-e2e",
        pid: process.pid,
      }),
    (error) => error.code === "EEXIST",
    "a live marker is ownership held by someone else",
  )
})

test("readRedisOwnerMarker treats an invalid shape as unknown and refuses", () => {
  for (const content of [
    "[]\n",
    "{}\n",
    '{"launcherPid":"not-an-integer","launcherStartTime":"1"}\n',
    '{"launcherPid":1,"launcherStartTime":" "}\n',
    '{"launcherPid":1}\n',
    "truncated",
  ]) {
    const base = mkdtempSync(join(scratch, "redis-invalid-"))
    const markerPath = redisOwnerMarkerPath(base)
    writeFileSync(markerPath, content)
    const markerState = readRedisOwnerMarker(markerPath)
    assert.equal(markerState.state, "unknown", content)
    const refusal = redisOwnershipRefusal(markerState, process.pid)
    assert.match(refusal, /cannot be validated/)
    assert.equal(refusal.includes(markerPath), true, "the refusal names the file")
  }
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

test("startFixtureRedis keeps the marker when a failed start may leave a container", async () => {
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

test("startFixtureRedis removes the marker when the failed start left nothing", async () => {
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

test("stopChildRecords does not signal a pid recycled by another process", async () => {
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
