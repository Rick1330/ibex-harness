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
  databaseIsStillStarting,
  discardFrozenAuthMarker,
  parseDsnHost,
  processStartTime,
  redact,
  resumeFrozenAuth,
} from "./real-stack.mjs"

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
    assert.equal(processState(child.pid), "T")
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

test("redact strips a 64-hex secret and leaves shorter and longer runs alone", () => {
  assert.equal(redact(`token=${"a".repeat(64)}`), "token=<redacted hex64>")
  assert.equal(redact(`short ${"b".repeat(63)}`), `short ${"b".repeat(63)}`)
  assert.equal(redact(`long ${"c".repeat(65)}`), `long ${"c".repeat(65)}`)
})

test("redact still strips JWTs and PATs after the hex rule", () => {
  assert.match(redact("eyJhbGciOiJSUzI1NiJ9.eyJvcmciOiJhIn0.c2ln"), /<redacted JWT>/)
  assert.match(redact(`ibex_pat_${"d".repeat(64)}`), /<redacted PAT>/)
})
