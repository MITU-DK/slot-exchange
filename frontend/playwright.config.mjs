import { existsSync } from "node:fs"
import { chromium, defineConfig } from "playwright/test"

// Local Linux installs can have Chrome but no matching Playwright browser cache.
const useChrome = !process.env.CI && !existsSync(chromium.executablePath()) && existsSync("/usr/bin/google-chrome")

export default defineConfig({
  testDir: "./e2e",
  timeout: 60000,
  expect: { timeout: 10000 },
  use: {
    baseURL: process.env.SLOT_TEST_URL || "https://127.0.0.1:8443",
    ignoreHTTPSErrors: true,
    channel: useChrome ? "chrome" : undefined,
  },
  workers: 1,
})
