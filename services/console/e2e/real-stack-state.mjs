/**
 * The real-stack state file.
 *
 * One place knows its name, its 0600 permissions, and the object shape the
 * browser journeys read. `real-stack.mjs` writes it after the tenant bootstrap;
 * `real-stack-journey.ts` and `real-auth-session.ts` read it. The run id is
 * minted by the launcher and passed in, so a worker restart in the same run
 * resolves the same id while a new launcher always publishes a new one.
 *
 * Nothing here holds a secret: the PAT is published as the 0600 file path the
 * bootstrap wrote, and the TOTP enrollment URI as its 0600 file path, never as
 * the token or secret itself.
 */
import { chmodSync, existsSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { join } from "node:path"

import {
  NONDEV_ENVIRONMENT,
  isNumericStartTime,
  launcherStillRunning,
  processIdentity,
  processStartTime,
} from "./real-stack-nondev.mjs"

export const STATE_FILE_NAME = "state.json"
export const LAUNCHER_MARKER_NAME = "launcher.json"

/** Absolute path of the state file inside a fixture state directory. */
export function stateFilePath(directory) {
  return join(directory, STATE_FILE_NAME)
}

/** Absolute path of the nondev launcher claim inside a fixture state directory. */
export function launcherMarkerPath(directory) {
  return join(directory, LAUNCHER_MARKER_NAME)
}

function launcherMarker(runId, profile, launcherStartTime) {
  return {
    runId,
    profile,
    launcherPid: process.pid,
    launcherStartTime,
    at: new Date().toISOString(),
  }
}

function isValidLauncherMarker(marker) {
  return (
    marker !== null &&
    typeof marker === "object" &&
    !Array.isArray(marker) &&
    Number.isInteger(marker.launcherPid) &&
    marker.launcherPid > 0 &&
    // A null start time is a marker written on a host without /proc (macOS,
    // the BSDs, Windows). It is valid: such a host falls back to pid liveness.
    // Any other non-numeric value is malformed and stays fail-closed.
    (marker.launcherStartTime === null || isNumericStartTime(marker.launcherStartTime))
  )
}

/**
 * Delete a launcher marker only while it still carries the exact content that
 * was read. Two launchers that both saw the same dead marker can otherwise each
 * delete and re-create it, and the second delete would remove the first
 * launcher's fresh claim. Any difference on the re-read is a lost race: refuse
 * and delete nothing.
 */
export function deleteLauncherMarkerIfUnchanged(path, expectedContent) {
  let current
  try {
    current = readFileSync(path, "utf8")
  } catch {
    return {
      removed: false,
      refusal:
        `state directory marker ${path} disappeared while this launcher was reclaiming it; ` +
        "another launcher won the claim. Refusing to adopt the state directory.",
    }
  }
  if (current !== expectedContent) {
    return {
      removed: false,
      refusal:
        `state directory marker ${path} changed while this launcher was reclaiming it; ` +
        "another launcher won the claim. Refusing to adopt the state directory.",
    }
  }
  rmSync(path, { force: true })
  return { removed: true }
}

/**
 * Claim a state directory for this launcher before any per-run secret is
 * written. The create is exclusive, and an existing marker is ownership held by
 * someone else until its pid + start time prove that launcher is gone: the same
 * guard the Auth freeze marker uses. Without this, a second nondev launcher
 * sharing `--state-dir` would overwrite the live run's per-tenant lifecycle
 * token files.
 *
 * On a host without /proc the start time is unavailable, so the marker records
 * `launcherStartTime: null` and the claim proceeds on pid liveness instead of
 * blocking every launch. That is weaker than the strict start-time check, which
 * still applies wherever /proc exists. `procRoot` is injectable for proofs.
 */
export function claimLauncherMarker(directory, { runId, profile, procRoot } = {}) {
  const path = launcherMarkerPath(directory)
  const identity = processIdentity(process.pid, procRoot)
  const launcherStartTime = identity.startTime
  if (!identity.pidOnly && (typeof launcherStartTime !== "string" || launcherStartTime === "")) {
    return {
      claimed: false,
      refusal:
        `cannot read the /proc start time for pid ${process.pid}; ownership of ${directory} ` +
        "cannot be proven, so the state directory is not adopted.",
    }
  }
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      writeFileSync(path, `${JSON.stringify(launcherMarker(runId, profile, launcherStartTime))}\n`, {
        mode: 0o600,
        flag: "wx",
      })
      chmodSync(path, 0o600)
      return { claimed: true }
    } catch (error) {
      if (error?.code !== "EEXIST") throw error
      let existingRaw
      let existing
      try {
        existingRaw = readFileSync(path, "utf8")
        existing = JSON.parse(existingRaw)
      } catch {
        return {
          claimed: false,
          refusal:
            `state directory ${directory} has an unreadable ${path}; its launcher cannot be proven gone, ` +
            "so it is not adopted. Remove it or choose another --state-dir.",
        }
      }
      if (!isValidLauncherMarker(existing)) {
        return {
          claimed: false,
          refusal:
            `state directory ${directory} has an invalid ${path}; its launcher cannot be proven gone, ` +
            "so it is not adopted. Remove it or choose another --state-dir.",
        }
      }
      if (
        existing.launcherPid === process.pid &&
        existing.launcherStartTime === launcherStartTime
      ) {
        return { claimed: true }
      }
      if (launcherStillRunning(existing)) {
        return {
          claimed: false,
          refusal:
            `state directory ${directory} is owned by launcher pid ${existing.launcherPid}, ` +
            "which is still running; refusing to adopt it. Wait for that run to finish, or " +
            "choose another --state-dir.",
        }
      }
      const reclaimed = deleteLauncherMarkerIfUnchanged(path, existingRaw)
      if (!reclaimed.removed) return { claimed: false, refusal: reclaimed.refusal }
    }
  }
  return {
    claimed: false,
    refusal: `could not claim ${path} for this launcher; refusing to adopt the state directory`,
  }
}

/**
 * Remove the launcher claim only when it still names this process and start
 * time. Best-effort and never throws: teardown calls this after a startup
 * failure, when the state directory may not exist yet, and a throw here would
 * mask the original error. No state directory or no marker means there is
 * nothing to remove.
 */
export function discardLauncherMarker(directory, { pid = process.pid, startTime = processStartTime(pid) } = {}) {
  if (typeof directory !== "string" || directory === "") return false
  try {
    const path = launcherMarkerPath(directory)
    if (!existsSync(path)) return false
    const raw = readFileSync(path, "utf8")
    const marker = JSON.parse(raw)
    if (marker?.launcherPid !== pid || marker?.launcherStartTime !== startTime) return false
    return deleteLauncherMarkerIfUnchanged(path, raw).removed
  } catch {
    return false
  }
}

// Fields the journeys consume from each provisioned tenant.
function tenantState(tenant) {
  return {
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
    // The nondev launcher enrolls each owner and publishes the 0600 URI file
    // path only; the URI itself (and its shared secret) stays in that file.
    ...(tenant.totpUriFile ? { totpUriFile: tenant.totpUriFile } : {}),
    ...(tenant.totpEnrolled === true ? { totpEnrolled: true } : {}),
  }
}

/**
 * Write `state.json` 0600 for one launcher invocation. `runId` is minted by the
 * caller and stays stable for that invocation; the nondev fields are published
 * only for the profile that populates them.
 */
export function writeState(file, { runId, baseURL, apiOrigin, profile, authPid, tenants }) {
  const state = {
    runId,
    generatedAt: new Date().toISOString(),
    baseURL,
    apiOrigin,
    services: {
      postgres: "real",
      authservice: "real",
      api: "real",
      bff: "real",
      browser: "real",
    },
    skipped: ["TEI/embeddings", "memory service", "workers", "ClickHouse"],
    ...(profile === "nondev"
      ? {
          profile,
          environment: NONDEV_ENVIRONMENT,
          totpEnabled: true,
          authPid,
          // The freeze marker records these so another launcher can tell a live
          // run that owns its freeze from a hard-killed one that abandoned it.
          launcherPid: process.pid,
          launcherStartTime: processStartTime(process.pid),
        }
      : {}),
    tenants: tenants.map(tenantState),
  }
  writeFileSync(file, JSON.stringify(state, null, 2), { mode: 0o600 })
  chmodSync(file, 0o600)
}

/** Read and parse the state file a launcher published for the current run. */
export function readStateFile(directory) {
  if (!directory) {
    throw new Error("IBEX_REAL_STATE_DIR is not set; run via e2e/playwright.real.config.ts")
  }
  const path = stateFilePath(directory)
  if (!existsSync(path)) {
    throw new Error(`the real stack did not publish ${path}; the launcher failed before readiness`)
  }
  return JSON.parse(readFileSync(path, "utf8"))
}
