/**
 * Ownership proofs for the real-stack fixture.
 *
 * Every test here answers one question: may this run adopt, signal, or delete
 * something it did not create? That covers the state directory marker, the
 * published state file, the Auth freeze marker, and the Redis owner marker.
 *
 * The process and Compose lifecycle proofs stay in `real-stack.test.mjs`. The
 * teardown proof below lives here because it consumes a freeze marker: it
 * asserts the shutdown order that marker ownership requires.
 */
import test, { after } from "node:test"
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import {
  STATE_DIR_MARKER,
  authFreezeMarkerPath,
  claimStateDir,
  clearFrozenAuthAfterStop,
  discardFrozenAuthMarker,
  discardRedisOwnerMarker,
  processStartTime,
  procStartTimeAvailable,
  readRedisOwnerMarker,
  redisOwnerMarkerPath,
  redisOwnerStillRunning,
  resumeFrozenAuth,
  resumeFrozenAuthForShutdown,
  stopChildRecords,
  waitForProcessGone,
  writeRedisOwnerMarker,
} from "./real-stack.mjs"
import { readStateFile, stateFilePath, writeState } from "./real-stack-state.mjs"
import { redisOwnershipRefusal } from "./real-stack-compose.mjs"
import { killQuietly } from "./real-stack-test-helpers.mjs"

const scratch = mkdtempSync(join(tmpdir(), "ibex-real-stack-ownership-"))
after(() => rmSync(scratch, { recursive: true, force: true }))

// The stopped/resumed-state proofs read /proc/<pid>/stat to observe that a
// process is in state `T` and to compare its recorded start time. A host
// without /proc (macOS, the BSDs, Windows) cannot produce that evidence, so
// those tests skip with this reason instead of timing out. Where /proc exists
// every assertion below still runs unchanged.
const procAvailable = procStartTimeAvailable()
const procUnavailable = procAvailable
  ? false
  : "requires a readable /proc to observe a process's stopped state and start time"
// The Redis owner marker records a /proc start time so a recycled pid cannot
// inherit the claim; without /proc the writer refuses rather than claim on a
// pid guess, so the marker proofs cannot run there.
const redisMarkerUnavailable = procAvailable
  ? false
  : "the Redis owner marker records a /proc start time, which this host does not provide"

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
  assert.equal(state.totpEnabled, true)
  assert.equal(state.authPid, 4242)
  assert.equal(state.launcherPid, process.pid)
  assert.equal(state.launcherStartTime, processStartTime(process.pid))
})

test("writeState publishes tenant TOTP URI paths without the shared secret", () => {
  const directory = mkdtempSync(join(scratch, "state-nondev-totp-"))
  const tenant = {
    ...stateTenant(directory, "alpha"),
    totpUriFile: join(directory, "alpha.totp.uri"),
    totpEnrolled: true,
  }
  writeState(stateFilePath(directory), {
    runId: "run-nondev-totp",
    baseURL: "https://127.0.0.1:3284",
    apiOrigin: "https://127.0.0.1:8010",
    profile: "nondev",
    authPid: 4242,
    tenants: [tenant],
  })
  const state = readStateFile(directory)
  assert.equal(state.tenants[0].totpUriFile, join(directory, "alpha.totp.uri"))
  assert.equal(state.tenants[0].totpEnrolled, true)
  const serialized = JSON.stringify(state)
  assert.equal(serialized.includes("otpauth://"), false)
  assert.equal(serialized.includes("secret="), false)
})

test("writeState omits TOTP fields for a development tenant", () => {
  const directory = mkdtempSync(join(scratch, "state-dev-totp-"))
  writeState(stateFilePath(directory), {
    runId: "run-dev-totp",
    baseURL: "https://127.0.0.1:3284",
    apiOrigin: "https://127.0.0.1:8010",
    profile: "development",
    authPid: null,
    tenants: [stateTenant(directory, "alpha")],
  })
  const state = readStateFile(directory)
  assert.equal("totpUriFile" in state.tenants[0], false)
  assert.equal("totpEnabled" in state, false)
})

test("readStateFile refuses a missing state file and a missing directory", () => {
  const directory = mkdtempSync(join(scratch, "state-absent-"))
  assert.throws(() => readStateFile(directory), /did not publish/)
  assert.throws(() => readStateFile(undefined), /IBEX_REAL_STATE_DIR is not set/)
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

test("resumeFrozenAuth SIGCONTs a frozen Auth whose pid, start time and command line match", { skip: procUnavailable }, async () => {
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

test("resumeFrozenAuth rejects a stale start time, signals nothing and deletes the marker", { skip: procUnavailable }, async () => {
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

test("resumeFrozenAuth leaves a marker owned by a still-running launcher", { skip: procUnavailable }, async () => {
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

test("resumeFrozenAuthForShutdown leaves a marker owned by another live launcher", { skip: procUnavailable }, async () => {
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

test("teardown SIGKILLs a suspended Auth after the group leader has exited", { skip: procUnavailable }, async () => {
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

test("redis owner marker refuses a container owned by a live launcher", { skip: redisMarkerUnavailable }, () => {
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

test("writeRedisOwnerMarker claims atomically and refuses a second claim", { skip: redisMarkerUnavailable }, () => {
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
