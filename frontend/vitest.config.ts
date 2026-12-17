import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
      // Keep in lockstep with vite.config.ts: kit resolves from source.
      "@gecx/companion-kit": fileURLToPath(new URL("../middleware/client/src", import.meta.url)),
    },
    // Keep in lockstep with vite.config.ts: one react instance.
    dedupe: ["react", "react-dom", "@assistant-ui/react"],
  },
  test: {
    environment: "jsdom",
    maxWorkers: 4,
    exclude: ["**/node_modules/**", "**/.git/**"],
    globals: true,
    setupFiles: "./vitest.setup.ts",
    testTimeout: 15000,
  },
});
