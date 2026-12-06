import { defineConfig, devices } from "@playwright/test"

const baseURL = "http://127.0.0.1:3280"

export default defineConfig({
  testDir: "./e2e",
  // The live suite needs the loopback operator stand-in and its sessions; it is
  // run by `playwright.live.config.ts` (test:e2e:live). The real-stack journey
  // needs PostgreSQL, AuthService and the Python API; it is run by
  // `e2e/playwright.real.config.ts` (test:e2e:real).
  testIgnore: [
    "live-d1.spec.ts",
    "login-journey.spec.ts",
    "tenant-journey.spec.ts",
    "real-tenant-journey.spec.ts",
    "real-clean-browser-journey.spec.ts",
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
