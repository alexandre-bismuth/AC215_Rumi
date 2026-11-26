// End-to-end tests: a real browser (Chromium) clicks through the running app, at desktop and
// phone width. Start the app first (make app), then `make test-e2e`; CI does the same in its app
// job. Each lane adds its flows as e2e/<area>.spec.js.
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000, // the first page waits for the API, and in live mode for the embed service
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
    // Tests that change the shared development user: after the others, one file at a time.
    { name: "last", testMatch: /\.last\.js$/, dependencies: ["desktop", "phone"], workers: 1, use: { ...devices["Desktop Chrome"] } },
  ],
});
