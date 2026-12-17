import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './tests', testMatch: '**/*.pw.ts', workers: 1, retries: 0, timeout: 60000,
  reporter: [['list'], ['json', {outputFile: 'results/report.json'}]],
  use: {baseURL: 'http://127.0.0.1:5197', viewport: {width: 1100, height: 950}, screenshot: 'only-on-failure', trace: 'retain-on-failure'},
  webServer: {command: 'npm run dev', url: 'http://127.0.0.1:5197', reuseExistingServer: false},
});
