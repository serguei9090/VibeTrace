import { defineConfig } from "@playwright/test";

const chromePath = process.env.PLAYWRIGHT_CHROME_PATH;
const e2eApiToken = process.env.VIBETRACE_API_TOKEN || "playwright-e2e-token";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30000,
  retries: 0,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://localhost:5173",
    headless: true,
    ...(chromePath ? { launchOptions: { executablePath: chromePath } } : {}),
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "uv run python -m vibetrace.server_api",
      cwd: "../..",
      port: 8000,
      reuseExistingServer: !process.env.CI,
      timeout: 30000,
      env: {
        ...process.env,
        VIBETRACE_API_TOKEN: e2eApiToken,
      },
    },
    {
      command: "bun run dev --port 5173",
      port: 5173,
      reuseExistingServer: !process.env.CI,
      timeout: 30000,
      env: {
        ...process.env,
        VITE_VIBETRACE_API_TOKEN: e2eApiToken,
      },
    },
  ],
});
