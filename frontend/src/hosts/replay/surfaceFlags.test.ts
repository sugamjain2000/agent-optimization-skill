import { afterEach, describe, expect, it, vi } from "vitest";

import {
  embeddedSurfaceFlags,
  storeSurfaceFlag,
  surfaceFlags,
} from "./surfaceFlags";

function stampMeta(name: string, content: string): HTMLMetaElement {
  const meta = document.createElement("meta");
  meta.setAttribute("name", name);
  meta.setAttribute("content", content);
  document.head.appendChild(meta);
  return meta;
}

afterEach(() => {
  window.localStorage.clear();
  document.head.innerHTML = "";
  vi.unstubAllGlobals();
});

describe("surfaceFlags", () => {
  it("falls back to the registry defaults with no other source", () => {
    expect(surfaceFlags()).toEqual({
      composers: "both",
      transport: "browser",
      seating: "paired",
    });
  });

  it("reads every stamped meta", () => {
    stampMeta("gecx:composers", "agent-only");
    stampMeta("gecx:transport", "chooser");
    stampMeta("gecx:seating", "single-player");
    expect(surfaceFlags()).toEqual({
      composers: "agent-only",
      transport: "chooser",
      seating: "single-player",
    });
  });

  it("prefers an explicit override over every other source", () => {
    stampMeta("gecx:composers", "none");
    window.localStorage.setItem("gecx.surface.composers", "agent-only");
    expect(surfaceFlags({ composers: "both" }).composers).toBe("both");
  });

  it("prefers localStorage over the served meta", () => {
    stampMeta("gecx:transport", "phone");
    window.localStorage.setItem("gecx.surface.transport", "chooser");
    expect(surfaceFlags().transport).toBe("chooser");
    storeSurfaceFlag("seating", "single-player");
    stampMeta("gecx:seating", "paired");
    expect(surfaceFlags().seating).toBe("single-player");
  });

  it("prefers the served meta over the build default", () => {
    vi.stubGlobal("__SURFACE_FLAGS__", { transport: "phone" });
    stampMeta("gecx:transport", "chooser");
    expect(surfaceFlags().transport).toBe("chooser");
  });

  it("uses the embedded build default ahead of the fallback", () => {
    vi.stubGlobal("__SURFACE_FLAGS__", {
      composers: "agent-only",
      seating: "single-player",
    });
    expect(surfaceFlags()).toEqual({
      composers: "agent-only",
      transport: "browser",
      seating: "single-player",
    });
  });

  it("ignores invalid values from every source and falls back per flag", () => {
    stampMeta("gecx:composers", "hologram");
    stampMeta("gecx:transport", "carrier-pigeon");
    window.localStorage.setItem("gecx.surface.seating", "crowded");
    vi.stubGlobal("__SURFACE_FLAGS__", { composers: "hologram", transport: "carrier-pigeon" });
    expect(surfaceFlags({ seating: "crowded" as never })).toEqual({
      composers: "both",
      transport: "browser",
      seating: "paired",
    });
  });

  it("keeps each flag independent when sources disagree", () => {
    stampMeta("gecx:composers", "none");
    window.localStorage.setItem("gecx.surface.transport", "phone");
    vi.stubGlobal("__SURFACE_FLAGS__", { seating: "single-player" });
    expect(surfaceFlags()).toEqual({
      composers: "none",
      transport: "phone",
      seating: "single-player",
    });
  });

  it("ignores a malformed embedded build table", () => {
    vi.stubGlobal("__SURFACE_FLAGS__", "chooser");
    expect(embeddedSurfaceFlags()).toBeUndefined();
    expect(surfaceFlags().transport).toBe("browser");
  });
});
