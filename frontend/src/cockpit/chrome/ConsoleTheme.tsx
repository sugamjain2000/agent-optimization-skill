import { useSyncExternalStore } from "react";

import { Select } from "@/baseline/components/ui/select";

type ConsoleTheme = "light" | "dark" | "system";
const STORAGE_KEY = "console-theme";
const CHANGE_EVENT = "console-theme-changed";

function preference(): ConsoleTheme {
  const value = document.documentElement.dataset.consoleTheme;
  return value === "dark" || value === "system" ? value : "light";
}

function applyTheme(theme: ConsoleTheme) {
  const dark = theme === "dark" || (theme === "system" && Boolean(window.matchMedia?.("(prefers-color-scheme: dark)").matches));
  const root = document.documentElement;
  root.dataset.consoleTheme = theme;
  root.classList.toggle("dark", dark);
  root.classList.toggle("gecx", !dark);
  root.classList.toggle("gecx-dark", dark);
  document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", dark ? "dark" : "light");
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

export function setConsoleTheme(theme: ConsoleTheme) {
  try { localStorage.setItem(STORAGE_KEY, theme); } catch { /* This tab still changes theme when storage is unavailable. */ }
  applyTheme(theme);
}

/** Entry points call this before mounting, so restored themes do not flash light. */
export function initializeConsoleTheme(): ConsoleTheme {
  let theme: ConsoleTheme = "light";
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "dark" || stored === "system") theme = stored;
  } catch { /* Light remains the fallback. */ }
  applyTheme(theme);
  return theme;
}

function subscribe(changed: () => void) {
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  const systemChanged = () => { if (preference() === "system") applyTheme("system"); };
  const storageChanged = (event: StorageEvent) => { if (event.key === STORAGE_KEY || event.key === null) initializeConsoleTheme(); };
  window.addEventListener(CHANGE_EVENT, changed);
  window.addEventListener("storage", storageChanged);
  media?.addEventListener("change", systemChanged);
  return () => {
    window.removeEventListener(CHANGE_EVENT, changed);
    window.removeEventListener("storage", storageChanged);
    media?.removeEventListener("change", systemChanged);
  };
}

export function useConsoleTheme() {
  const value = useSyncExternalStore(subscribe, () => `${preference()}:${document.documentElement.classList.contains("dark")}`);
  return { theme: value.split(":")[0] as ConsoleTheme, dark: value.endsWith(":true") };
}

export function ConsoleThemeSelector() {
  const { theme } = useConsoleTheme();
  return <label className="flex items-center gap-2 text-xs">Theme
    <Select aria-label="Theme" value={theme} onChange={event => setConsoleTheme(event.target.value as ConsoleTheme)} className="h-auto px-2 py-1">
      <option value="light">Light</option><option value="dark">Dark</option><option value="system">System</option>
    </Select>
  </label>;
}
