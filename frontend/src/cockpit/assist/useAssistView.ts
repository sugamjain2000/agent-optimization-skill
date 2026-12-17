import { useSyncExternalStore } from "react";
import { resolveCompanionUi, storeCompanionUi, type CompanionUiMode } from "./companionUi";
import { assistViewSettings, embeddedAssistViewSettings } from "./view-settings";

// The operator's renderer choice persists in localStorage (the resolver's
// second precedence), so it survives reloads and host remounts. A locked
// build (`allow_switch: false`) ignores the stored choice — the build's CSP
// marker could not serve the other surface anyway.
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const select = (renderer: CompanionUiMode) => {
  if (!assistViewSettings().allow_switch) return;
  storeCompanionUi(renderer);
  listeners.forEach(listener => listener());
};

export function useAssistView(explicit?: CompanionUiMode | null) {
  const snapshot = () => {
    if (explicit === "react" || explicit === "uim") return explicit;
    const embedded = embeddedAssistViewSettings();
    if (embedded && !embedded.allow_switch) {
      return embedded.default === "google-ui-modules" ? "uim" : "react";
    }
    return resolveCompanionUi();
  };
  const renderer = useSyncExternalStore(subscribe, snapshot, snapshot);
  return { renderer, onRendererChange: assistViewSettings().allow_switch ? select : undefined };
}
