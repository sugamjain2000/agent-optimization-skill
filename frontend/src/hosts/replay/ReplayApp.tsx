import { ConsoleThemeSelector } from "../../cockpit/chrome/ConsoleTheme";
import { ReplaySurface } from "./ReplaySurface";

/** The standalone Companion Replay app: the vendored engine plus this
 * console's own header chrome. Renderer choice is the `gecx:companion-ui`
 * permutation, not an in-app control. */
export function ReplayApp() {
  return <main className="flex h-dvh flex-col" aria-label="Companion Replay">
    <ReplaySurface
      header={<header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b bg-card px-4 py-2">
        <h1 className="text-sm font-semibold">Agent Assist</h1><ConsoleThemeSelector />
      </header>} />
  </main>;
}
