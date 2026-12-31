import { defineConfig, devices } from "@playwright/test"

const baseURL = "https://127.0.0.1:3282"

export default defineConfig({
  testDir: "./e2e",
  testMatch: [
    "live-d1.spec.ts",
    "live-parity.spec.ts",
    "live-parity-detail.spec.ts",
    "login-journey.spec.ts",
    "tenant-journey.spec.ts",
    "live-agent-mutation.spec.ts",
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
  },
  webServer: {
    command: "node e2e/live-stack.mjs",
    url: baseURL,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
