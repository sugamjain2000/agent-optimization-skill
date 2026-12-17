import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "smol-toml";
import type { Plugin } from "vite";
import { validateAssistViewSettings } from "../src/cockpit/assist/view-settings.ts";

/** Both frontend builds read the same customer settings; only this table is bundled. */
export function assistViewBuild(): Plugin {
  const repo = fileURLToPath(new URL("../../", import.meta.url));
  const file = path.resolve(repo, process.env.CONSOLE_BUILD_DIR ?? "demo-build/03-build", "front-end/demo.toml");
  return {
    name: "assist-view-build-settings",
    config() {
      const settings = validateAssistViewSettings(parse(readFileSync(file, "utf8")).assist_view);
      return { define: { __ASSIST_VIEW_SETTINGS__: JSON.stringify(settings) } };
    },
    configureServer(server) {
      server.watcher.add(file);
      const restart = (changed: string) => { if (path.resolve(changed) === file) void server.restart(); };
      server.watcher.on("change", restart);
      server.httpServer?.once("close", () => server.watcher.off("change", restart));
    },
  };
}
