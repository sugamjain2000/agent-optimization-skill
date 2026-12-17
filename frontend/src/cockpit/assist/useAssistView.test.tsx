import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { resolveCompanionUi } from "./companionUi";
import { useAssistView } from "./useAssistView";
import { validateAssistViewSettings } from "./view-settings";

const STORAGE_KEY = "gecx.companion-ui";
const META_NAME = "gecx:companion-ui";

function stampMeta(content: string) {
  const meta = document.createElement("meta");
  meta.setAttribute("name", META_NAME);
  meta.setAttribute("content", content);
  document.head.append(meta);
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.querySelectorAll(`meta[name="${META_NAME}"]`).forEach(node => node.remove());
});

test("an omitted table preserves the custom UI and permits switching", () => {
  expect(validateAssistViewSettings(undefined)).toEqual({ default: "custom", allow_switch: true });
});

test.each([null, [], new Date(), { default: "native" }, { allow_switch: "false" }, { allow_switch: null }, { default: null }, { typo: true }])("invalid settings fail at build time: %j", value => {
  expect(() => validateAssistViewSettings(value)).toThrow();
});

test("the resolver falls back to UIM when nothing else names a surface", () => {
  expect(resolveCompanionUi()).toBe("uim");
});

test("resolver precedence: explicit, localStorage, meta, build, UIM", () => {
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "custom", allow_switch: true });
  stampMeta("uim");
  window.localStorage.setItem(STORAGE_KEY, "react");
  expect(resolveCompanionUi("uim")).toBe("uim");
  expect(resolveCompanionUi()).toBe("react");
  window.localStorage.removeItem(STORAGE_KEY);
  expect(resolveCompanionUi()).toBe("uim");
  document.querySelector(`meta[name="${META_NAME}"]`)!.remove();
  expect(resolveCompanionUi()).toBe("react");
});

test("the Google default applies without a backend and a choice survives host remounts", () => {
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "google-ui-modules", allow_switch: true });
  const first = renderHook(useAssistView);
  expect(first.result.current.renderer).toBe("uim");
  act(() => first.result.current.onRendererChange?.("react"));
  const second = renderHook(useAssistView);
  expect(second.result.current.renderer).toBe("react");
  act(() => first.result.current.onRendererChange?.("uim"));
  expect(second.result.current.renderer).toBe("uim");
  first.unmount();
  second.unmount();
  const next = renderHook(useAssistView);
  expect(next.result.current.renderer).toBe("uim");
});

test("an explicit host override wins over the stored choice", () => {
  window.localStorage.setItem(STORAGE_KEY, "react");
  const hook = renderHook(() => useAssistView("uim"));
  expect(hook.result.current.renderer).toBe("uim");
});

test("a locked build honors its default even after a previous view selection", () => {
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "custom", allow_switch: true });
  const hook = renderHook(useAssistView);
  act(() => hook.result.current.onRendererChange?.("react"));
  expect(window.localStorage.getItem(STORAGE_KEY)).toBe("react");
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "google-ui-modules", allow_switch: false });
  hook.rerender();
  expect(hook.result.current.renderer).toBe("uim");
  expect(hook.result.current.onRendererChange).toBeUndefined();
});
