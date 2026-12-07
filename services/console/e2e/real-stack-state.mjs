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
 * bootstrap wrote, never as the token itself.
 */
import { chmodSync, existsSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"

import { NONDEV_ENVIRONMENT, processStartTime } from "./real-stack-nondev.mjs"

export const STATE_FILE_NAME = "state.json"

/** Absolute path of the state file inside a fixture state directory. */
export function stateFilePath(directory) {
  return join(directory, STATE_FILE_NAME)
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
