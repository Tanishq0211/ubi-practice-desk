import { defineConfig } from "@playwright/test"

export default defineConfig({
  testDir: "./tests",
  timeout: 90_000,
  use: {
    baseURL: process.env.PD_BROWSER_URL || "http://127.0.0.1:8000",
    channel: process.env.PD_BROWSER_CHANNEL,
    viewport: { width: 1440, height: 960 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
})
