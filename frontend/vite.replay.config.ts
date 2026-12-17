import { assistViewBuild } from "./build/assist-view.ts";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

function replayBoundary(): Plugin {
  const root = fileURLToPath(new URL("../", import.meta.url));
  return {
    name: "replay-only-source-boundary",
    generateBundle(_options, bundle) {
      const sources = [...new Set(Object.values(bundle).flatMap(item => item.type === "chunk" ? Object.keys(item.modules) : []))]
        .map(id => id.replaceAll("\\", "/").split("?")[0] ?? id).filter(id => id.startsWith(root) && !id.includes("/node_modules/"))
        .map(id => id.slice(root.length)).sort();
      const invalid = sources.filter(id => {
        if (id.startsWith("middleware/client/src/")) return !/^middleware\/client\/src\/(replay\/|uim\/|assistant-ui\/(state|stream-adapter)\.ts$|core\/(types|canonical-reducer|guidance-feed|recording|recording-schema|recording-schema-validator)\.ts$)/.test(id);
        if (id.startsWith("frontend/src/hosts/")) return !/^frontend\/src\/hosts\/(replay\/|guided\/(RecordingPlayer|GuidedDemoControls|useGuidedDemo)\.tsx?$)/.test(id);
        if (id.startsWith("frontend/src/state/")) return !/^frontend\/src\/state\/(companionState|conversationState)\.ts$/.test(id);
        return /^frontend\/src\/(api\/|config\/|media\/)/.test(id);
      });
      if (invalid.length) this.error(`Live source entered the standalone Replay bundle: ${invalid.join(", ")}`);
      this.emitFile({ type: "asset", fileName: "replay-build.json", source: JSON.stringify({ mode: "companion-replay", sources }, null, 2) + "\n" });
    },
  };
}

/** Standalone distribution: no live host, package assets, or provider runtime. */
export default defineConfig({
  plugins: [assistViewBuild(), react(), tailwindcss(), replayBoundary()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
      "@gecx/companion-kit": fileURLToPath(new URL("../middleware/client/src", import.meta.url)),
    },
    dedupe: ["react", "react-dom", "@assistant-ui/react"],
  },
  build: {
    outDir: "dist-replay",
    rollupOptions: { input: { replay: "replay.html" } },
  },
});
