import { defineConfig, devices } from "@playwright/test"

const baseURL = "http://127.0.0.1:3280"

export default defineConfig({
  testDir: "./e2e",
  // The live suite needs the loopback operator stand-in and its sessions; it is
  // run by `playwright.live.config.ts` (test:e2e:live). The real-stack journeys
  // need PostgreSQL, AuthService and the Python API; they are run by
  // `e2e/playwright.real.config.ts` (test:e2e:real). The Auth-owned session proof
  // needs the nondev profile and is run by
  // `e2e/playwright.real-auth.config.ts` (test:e2e:real:auth). The P0-05
  // two-organisation mutation journey needs the TOTP-enabled nondev profile and
  // is run by `e2e/playwright.real-mutation.config.ts` (test:e2e:real:mutation).
  testIgnore: [
    "live-d1.spec.ts",
    "live-parity.spec.ts",
    "live-parity-detail.spec.ts",
    "login-journey.spec.ts",
    "tenant-journey.spec.ts",
    "live-agent-mutation.spec.ts",
    "real-tenant-journey.spec.ts",
    "real-clean-browser-journey.spec.ts",
    "real-auth-session.spec.ts",
    "real-agent-mutation-journey.spec.ts",
    // node:test unit suites, not Playwright specs. Without this ignore
    // Playwright imports them as test files and runs the Node test runner
    // inside the browser gate.
    "real-stack*.test.mjs",
  ],
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    channel: "chromium",
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "corepack pnpm exec nuxt dev --no-tui --host 127.0.0.1 --port 3280",
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
})
