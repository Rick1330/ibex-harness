import { mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { defineConfig, devices } from "@playwright/test"

/**
 * The reduced-but-real two-organisation journey.
 *
 * `real-stack.mjs` starts PostgreSQL, AuthService, the Python API, the Nuxt
 * Console and its Nitro BFF. The browser is Playwright's Chromium. TEI, the
 * memory service, workers and ClickHouse are skipped; operator metadata reads
 * do not use them. P2-07 stays open.
 *
 * The state directory is created here so the launcher and the spec share one
 * exactly-resolved path without either writing a pointer outside it. It is
 * marked `created-by-real-stack` so the launcher recognises it as fixture-owned
 * and removes it on shutdown(0), which is what SIGTERM maps to during
 * Playwright's graceful shutdown — including when a test has failed. Only a
 * launcher-side failure (shutdown(1), e.g. a step that cannot start) preserves
 * it for diagnosis (PATs included, 0600).
 */
const here = dirname(fileURLToPath(import.meta.url))
const baseURL = "https://127.0.0.1:3284"
// A relative IBEX_REAL_STATE_DIR would otherwise resolve against `e2e/` here
// and against the launcher's cwd in real-stack.mjs. Resolve it once, against
// this file's directory, and hand the launcher the absolute path through the
// environment. The path is never interpolated into the shell command below:
// webServer.command runs through a shell, so `$` or backticks in the path would
// expand there. IBEX_REAL_STATE_DIR carries it verbatim instead.
const configuredStateDir = process.env.IBEX_REAL_STATE_DIR?.trim()
let stateDir: string
if (configuredStateDir) {
  stateDir = resolve(here, configuredStateDir)
} else {
  // Playwright evaluates this config in the main process and again in each
  // worker. Creating a directory on every evaluation would give the launcher and
  // the spec different paths; create it once, mark it as fixture-owned, and let
  // the worker inherit it through the environment instead.
  stateDir = mkdtempSync(join(tmpdir(), "ibex-real-e2e-state-"))
  writeFileSync(join(stateDir, "created-by-real-stack"), "created-by-real-stack\n", { mode: 0o600 })
}
process.env.IBEX_REAL_STATE_DIR = stateDir

const webServerEnv: Record<string, string> = {}
for (const [key, value] of Object.entries(process.env)) {
  if (value !== undefined) webServerEnv[key] = value
}
webServerEnv.IBEX_REAL_STATE_DIR = stateDir
// The clean-browser journey asserts the session cookies carry `Secure`. The API
// defaults `DASHBOARD_COOKIE_SECURE` to false in development; this is a
// deployment setting, not a code path, so the stack runs its development flow
// with the production cookie flag. The browser trusts the fixture certificate.
// The pin is what production requires: `services/api/app/config.py:440-442`
// refuses to start with a non-Secure cookie outside development, so the flag is
// the only thing keeping that contract under test on this development stack.
webServerEnv.DASHBOARD_COOKIE_SECURE = "true"

export default defineConfig({
  testDir: here,
  testMatch: ["real-tenant-journey.spec.ts", "real-clean-browser-journey.spec.ts"],
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    channel: "chromium",
    baseURL,
    // Only the browser's trust of the Console's own one-day certificate. The
    // Node BFF verifies the API through NODE_EXTRA_CA_CERTS, never by disabling
    // certificate verification.
    ignoreHTTPSErrors: true,
    // Tracing is off: the login POST carries a real bootstrap PAT in its body,
    // and Playwright traces record network payloads (a password input field
    // does not mask the request body). This fixture's evidence does not need a
    // trace.
    trace: "off",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "node real-stack.mjs",
    cwd: here,
    url: `${baseURL}/login`,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 600_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 120_000 },
    env: webServerEnv,
  },
})
