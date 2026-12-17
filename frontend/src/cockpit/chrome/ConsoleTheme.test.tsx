import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ConsoleThemeSelector, initializeConsoleTheme, setConsoleTheme } from "./ConsoleTheme";

afterEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.consoleTheme;
  document.documentElement.classList.remove("dark", "gecx", "gecx-dark");
  vi.unstubAllGlobals();
});

test("starts light, persists an explicit choice, and restores it before mounting", () => {
  expect(initializeConsoleTheme()).toBe("light");
  render(<ConsoleThemeSelector />);
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "dark" } });
  expect(document.documentElement).toHaveClass("gecx-dark");
  document.documentElement.classList.remove("dark", "gecx-dark");
  expect(initializeConsoleTheme()).toBe("dark");
  expect(document.documentElement).toHaveClass("dark", "gecx-dark");
});

test("follows system changes only for System and releases the media listener", () => {
  let dark = false;
  const listeners = new Set<() => void>();
  vi.stubGlobal("matchMedia", () => ({ get matches() { return dark; },
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn) }));
  initializeConsoleTheme();
  const view = render(<ConsoleThemeSelector />);
  act(() => setConsoleTheme("system"));
  act(() => { dark = true; listeners.forEach(fn => fn()); });
  expect(document.documentElement).toHaveClass("gecx-dark");
  act(() => setConsoleTheme("light"));
  act(() => { listeners.forEach(fn => fn()); });
  expect(document.documentElement).not.toHaveClass("gecx-dark");
  view.unmount();
  expect(listeners.size).toBe(0);
});
