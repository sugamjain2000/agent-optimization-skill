import { defineConfig, devices } from "@playwright/test";

process.env.CONSOLE_BUILD_DIR = "demo-build/demo-example/03-build";

export default defineConfig({
  testDir: "./acceptance",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 8_000 },
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:5173",
    channel: "chrome",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "uv run uvicorn acceptance.hermetic_app:create_app --factory --host 127.0.0.1 --port 8181",
      cwd: "../middleware/gateway",
      env: {
        CLOUDSDK_CONFIG: "/__hermetic_acceptance_no_gcloud__",
        GOOGLE_APPLICATION_CREDENTIALS: "/__hermetic_acceptance_no_credentials__",
      },
      url: "http://127.0.0.1:8181/api/healthz",
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173 --strictPort",
      cwd: ".",
      url: "http://127.0.0.1:5173/join.html",
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
