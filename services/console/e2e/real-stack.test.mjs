import test, { after } from "node:test"
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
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
  isAuthServerCommandLine,
  parseDsnHost,
  processStartTime,
  redact,
  resolveRedisPort,
  resumeFrozenAuth,
  resumeFrozenAuthForShutdown,
  stopChildRecords,
} from "./real-stack.mjs"
import { composeInvocationPrefix } from "./real-stack-compose.mjs"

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

test("teardown removes a frozen Auth after the group leader has exited", async () => {
  const { group, pid } = await spawnGroupWithFrozenMember()
  const base = join(scratch, "teardown")
  const stateDirectory = join(base, "state")
  mkdirSync(stateDirectory, { recursive: true })
  const marker = authFreezeMarkerPath(base)
  try {
    writeFileSync(
      marker,
      `${JSON.stringify({ pid, startTime: processStartTime(pid), stateDir: stateDirectory })}\n`,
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
    await stopChildRecords([{ child: group }])
    const removed = await clearFrozenAuthAfterStop(frozen, stateDirectory, base, 8_000)

    assert.equal(removed, true, "the marker was removed")
    assert.equal(processStartTime(pid), null, "the frozen Auth pid is gone")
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

test("redact strips a 64-hex secret and leaves shorter and longer runs alone", () => {
  assert.equal(redact(`token=${"a".repeat(64)}`), "token=<redacted hex64>")
  assert.equal(redact(`short ${"b".repeat(63)}`), `short ${"b".repeat(63)}`)
  assert.equal(redact(`long ${"c".repeat(65)}`), `long ${"c".repeat(65)}`)
})

test("redact still strips JWTs and PATs after the hex rule", () => {
  assert.match(redact("eyJhbGciOiJSUzI1NiJ9.eyJvcmciOiJhIn0.c2ln"), /<redacted JWT>/)
  assert.match(redact(`ibex_pat_${"d".repeat(64)}`), /<redacted PAT>/)
})
