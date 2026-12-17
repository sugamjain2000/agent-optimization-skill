import { assistViewBuild } from "./build/assist-view.ts";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const repoRoot = fileURLToPath(new URL("..", import.meta.url));
const buildRoot = path.resolve(repoRoot, process.env.CONSOLE_BUILD_DIR ?? "demo-build/03-build");
const recordingsRoot = path.join(buildRoot, "companion-replay", "recordings");
const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const devGateway = process.env.CONSOLE_GATEWAY_URL ?? "http://127.0.0.1:8181";

/** Dev only: stamp the same gecx:* surface metas the gateway stamps into
 * served HTML, fetched from the running backend so the resolved values match
 * (config layering, env overrides, build manifest). Without a backend the
 * page serves unstamped and flags fall back to their defaults, as before. */
function stampSurfaceMetas(): Plugin {
  return {
    name: "stamp-surface-metas",
    apply: "serve",
    async transformIndexHtml(html) {
      let metas: Record<string, string>;
      try {
        const res = await fetch(`${devGateway}/api/v1/surface/metas`);
        if (!res.ok) return html;
        metas = await res.json() as Record<string, string>;
      } catch {
        return html;
      }
      const tags = Object.entries(metas)
        .map(([name, content]) => `<meta name="${name}" content="${content}">`)
        .join("");
      return html.replace(/<head[^>]*>/, (head) => `${head}\n    ${tags}`);
    },
  };
}

/** Publish only selected-build recording JSON; configuration and tools stay private. */
function serveDemoRecordings(): Plugin {
  let outDir = "dist";
  return {
    name: "serve-demo-recordings",
    configResolved(config) { outDir = config.build.outDir; },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (!req.url?.startsWith("/demo-recordings/")) return next();
        const name = req.url.slice("/demo-recordings/".length).split("?")[0] ?? "";
        if (!/^[a-zA-Z0-9_-]+\.json$/.test(name)) return next();
        const filePath = path.join(recordingsRoot, name);
        if (!existsSync(filePath)) return next();
        res.setHeader("Content-Type", "application/json");
        res.end(readFileSync(filePath));
      });
    },
    closeBundle() {
      if (!existsSync(recordingsRoot)) return;
      const destRoot = path.isAbsolute(outDir) ? outDir : path.join(frontendRoot, outDir);
      const dest = path.join(destRoot, "demo-recordings");
      mkdirSync(dest, { recursive: true });
      for (const file of readdirSync(recordingsRoot, { withFileTypes: true })) {
        if (file.isFile() && /^[a-zA-Z0-9_-]+\.json$/.test(file.name)) {
          copyFileSync(path.join(recordingsRoot, file.name), path.join(dest, file.name));
        }
      }
    },
  };
}

export default defineConfig({
  plugins: [assistViewBuild(), react(), tailwindcss(), serveDemoRecordings(), stampSurfaceMetas()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
      // Monorepo-phase resolution: consume the kit from source so no
      // dist build-order coupling exists (migration spec M1).
      "@gecx/companion-kit": fileURLToPath(new URL("../middleware/client/src", import.meta.url)),
    },
    // The kit's own node_modules carries react/@assistant-ui copies for
    // its self-gates; the app must resolve one instance of each.
    dedupe: ["react", "react-dom", "@assistant-ui/react"],
  },
  build: {
    rollupOptions: {
      input: {
        console: "index.html",
        catalog: "catalog.html",
        demo: "demo.html",
        join: "join.html",
        joinUim: "join-uim.html",
        guided: "guided.html",
        replay: "replay.html",
      },
    },
  },
  server: {
    host: "127.0.0.1",
    port: process.env.PORT ? Number(process.env.PORT) : 5173,
    proxy: {
      "/invite": { target: devGateway },
      "/api/replay": { target: devGateway },
      "/api": {
        target: devGateway,
        ws: true,
      },
    },
  },
});
