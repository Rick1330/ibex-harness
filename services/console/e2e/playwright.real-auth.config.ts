import { mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { defineConfig, devices } from "@playwright/test"

/**
 * The real non-development, Auth-owned operator session proof.
 *
 * `real-stack.mjs` runs with `IBEX_REAL_PROFILE=nondev`: staging AuthService and
 * API, RS256 session issuance over TLS gRPC to AuthService, and a real Redis.
 * The browser is Playwright's Chromium. TEI, the memory service, workers and
 * ClickHouse are skipped; operator metadata reads do not use them.
 *
 * Only `real-auth-session.spec.ts` runs here. The development journeys keep
 * their own config and fixtures unchanged.
 *
 * Tracing and video are off because the login request body carries a real
 * bootstrap PAT and Playwright would record it. Screenshots are captured only on
 * failure, after the login request has completed.
 *
 * The state directory is created once here, marked `created-by-real-stack`, and
 * handed to the launcher through the environment. The launcher owns it and
 * removes it on successful shutdown, which is what SIGTERM maps to during
 * Playwright's graceful teardown.
 */
const here = dirname(fileURLToPath(import.meta.url))
const baseURL = "https://127.0.0.1:3284"
const configuredStateDir = process.env.IBEX_REAL_STATE_DIR?.trim()
let stateDir: string
if (configuredStateDir) {
  stateDir = resolve(here, configuredStateDir)
} else {
  stateDir = mkdtempSync(join(tmpdir(), "ibex-real-auth-state-"))
  writeFileSync(join(stateDir, "created-by-real-stack"), "created-by-real-stack\n", { mode: 0o600 })
}
process.env.IBEX_REAL_STATE_DIR = stateDir
process.env.IBEX_REAL_PROFILE = "nondev"

const webServerEnv: Record<string, string> = {}
for (const [key, value] of Object.entries(process.env)) {
  if (value !== undefined) webServerEnv[key] = value
}
webServerEnv.IBEX_REAL_STATE_DIR = stateDir
webServerEnv.IBEX_REAL_PROFILE = "nondev"
webServerEnv.DASHBOARD_COOKIE_SECURE = "true"

export default defineConfig({
  testDir: here,
  testMatch: ["real-auth-session.spec.ts"],
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: 0,
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    channel: "chromium",
    baseURL,
    // Only the browser's trust of the Console's own one-day certificate. The
    // Node BFF verifies the API through NODE_EXTRA_CA_CERTS, never by disabling
    // certificate verification.
    ignoreHTTPSErrors: true,
    trace: "off",
    video: "off",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "node real-stack.mjs",
    cwd: here,
    url: `${baseURL}/login`,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 600_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 180_000 },
    env: webServerEnv,
  },
})
