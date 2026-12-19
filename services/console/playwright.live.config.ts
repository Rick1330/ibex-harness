import { mkdirSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

import { defineConfig, devices } from "@playwright/test"

const baseURL = "https://127.0.0.1:3282"

// Chromium is launched with `--disable-dev-shm-usage` by Playwright, so its
// 2 MiB shared-memory temp files go to TMPDIR. A host whose /tmp is a tmpfs
// already holding workspace data can fill that mount across repeated Nuxt dev
// navigations, after which Chromium fails with net::ERR_INSUFFICIENT_RESOURCES.
// Point only the browser's temp directory at a disk-backed cache directory so
// the full journeys are not constrained by /tmp; assertions are unchanged.
const cacheRoot = process.env.XDG_CACHE_HOME ?? path.join(homedir(), ".cache")
const browserTmpDir =
  process.env.IBEX_CONSOLE_PLAYWRIGHT_TMPDIR ??
  path.join(cacheRoot, "ibex-console-live-chromium")
mkdirSync(browserTmpDir, { recursive: true })

export default defineConfig({
  testDir: "./e2e",
  testMatch: [
    "live-d1.spec.ts",
    "login-journey.spec.ts",
    "tenant-journey.spec.ts",
  ],
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    channel: "chromium",
    baseURL,
    ignoreHTTPSErrors: true,
    trace: "on",
    screenshot: "only-on-failure",
    launchOptions: {
      env: { ...process.env, TMPDIR: browserTmpDir },
    },
  },
  webServer: {
    command: "node e2e/live-stack.mjs",
    url: baseURL,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
