import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:15173";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  workers: 4,
  use: { baseURL, browserName: "chromium" },
  webServer: { command: "npm run dev -- --port 15173 --bypass-lock", url: baseURL, reuseExistingServer: false },
});
