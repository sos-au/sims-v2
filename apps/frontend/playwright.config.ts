import { defineConfig, devices } from "@playwright/test";

const artifactDir = process.env.PLAYWRIGHT_ARTIFACT_DIR ?? ".cache/playwright";

export default defineConfig({
  testDir: "./e2e/harness",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  outputDir: `${artifactDir}/test-results`,
  globalSetup: "./e2e/harness/global-setup.ts",
  globalTeardown: "./e2e/harness/global-teardown.ts",
  reporter: [
    ["list"],
    ["junit", { outputFile: `${artifactDir}/junit.xml` }],
    ["html", { outputFolder: `${artifactDir}/report`, open: "never" }],
  ],
  use: {
    baseURL: process.env.SIMS_E2E_FRONTEND_URL ?? "http://localhost:13100",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [
    {
      name: "chromium-desktop",
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "chromium-mobile",
      use: { ...devices["Pixel 7"] },
    },
  ],
});
