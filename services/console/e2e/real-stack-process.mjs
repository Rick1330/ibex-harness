/**
 * Child-process teardown for `real-stack.mjs`.
 *
 * The final sweep must reach orphaned group members without signalling a pid
 * the operating system has recycled after the leader exited. Split out of the
 * launcher to keep it inside the file-size gate.
 */
import { once } from "node:events"

import { processStartTime, sleep } from "./real-stack-nondev.mjs"

// Signal a child's whole process group. The signal must reach the group, not
// only the group leader: `go run` exits while the compiled Auth it started can
// still be alive in the same group.
function signalProcessGroup(pid, signal) {
  try {
    process.kill(-pid, signal)
  } catch {
    try {
      process.kill(pid, signal)
    } catch {
      // already gone
    }
  }
}

function signalRecord(record, signal) {
  const pid = record?.child?.pid
  if (!Number.isInteger(pid) || pid <= 0) return
  const recorded = record.startTime
  if (typeof recorded === "string" && recorded !== "") {
    const current = processStartTime(pid)
    // A live pid with a different start time was recycled; never signal it.
    // A null start time means the leader is gone, which is the orphan-group
    // case the final sweep exists for; `kill(-pid)` then reaches the group.
    if (current !== null && current !== recorded) return
  }
  signalProcessGroup(pid, signal)
}

/**
 * Stop child records and always finish with SIGKILL to every group, even when the
 * group leader's `exitCode` is already set. A stopped or orphaned member cannot be
 * reached through the leader's exit state, and skipping the group SIGKILL leaves
 * it running. Exported so the unit test can prove that guarantee.
 */
export async function stopChildRecords(records) {
  for (const record of [...records].reverse()) {
    signalRecord(record, "SIGTERM")
  }
  // A process killed by a signal has `exitCode === null` and `signalCode` set, so
  // both must count as exited or the wait below blocks for the full grace.
  const exited = (record) => record.child.exitCode !== null || record.child.signalCode !== null
  await Promise.race([
    Promise.all(
      records.map((record) => (exited(record) ? Promise.resolve() : once(record.child, "exit").catch(() => {}))),
    ),
    sleep(6_000),
  ])
  // Unconditional: the leader having exited says nothing about the group.
  for (const record of records) signalRecord(record, "SIGKILL")
}
