/** Mount-time surface composition flags (spec: uim-connector-transport).
 *
 * The deployment composes the page through `gecx:*` meta tags stamped into
 * the served HTML; runtime controls (the transport chooser) pick within what
 * the surface exposes. This reader is a sibling of `resolveCompanionUi` and
 * shares its precedence chain per flag: explicit host override → the
 * operator's persisted localStorage choice → the served `<meta>` → the
 * bundle's build default (`__SURFACE_FLAGS__`, embedded by a consumer's own
 * build; undefined in this console's) → the flag's safe fallback.
 *
 * The registry is closed: a new flag is a schema field in this file plus a
 * stamped meta and a spec row — never a free-form name. It lives under
 * `hosts/replay/` so the `replay-hosts` vendor manifest carries it.
 */
export interface SurfaceFlags {
  /** Which text composers the surface mounts: both speaker roles, the agent
   * alone, or none (an audio-only surface). */
  composers: "both" | "agent-only" | "none";
  /** The call's audio transport: "chooser" exposes the operator control; a
   * fixed value pins browser microphone, a paired second browser, or phone. */
  transport: "chooser" | "browser" | "paired" | "phone";
  /** "paired" allows a second browser to seat the caller; "single-player" is
   * one presenter playing both roles. */
  seating: "paired" | "single-player";
}

interface FlagSpec<T extends string> {
  meta: string;
  storage: string;
  values: readonly T[];
  fallback: T;
}

const REGISTRY: { [K in keyof SurfaceFlags]: FlagSpec<SurfaceFlags[K]> } = {
  composers: {
    meta: "gecx:composers",
    storage: "gecx.surface.composers",
    values: ["both", "agent-only", "none"],
    fallback: "both",
  },
  transport: {
    meta: "gecx:transport",
    storage: "gecx.surface.transport",
    values: ["chooser", "browser", "paired", "phone"],
    fallback: "browser",
  },
  seating: {
    meta: "gecx:seating",
    storage: "gecx.surface.seating",
    values: ["paired", "single-player"],
    fallback: "paired",
  },
};

declare const __SURFACE_FLAGS__: Partial<Record<keyof SurfaceFlags, string>> | undefined;

function valid<T extends string>(spec: FlagSpec<T>, value: unknown): T | undefined {
  return typeof value === "string" && (spec.values as readonly string[]).includes(value)
    ? value as T
    : undefined;
}

/** The build's embedded composition defaults, validated per flag. */
export function embeddedSurfaceFlags(): Partial<SurfaceFlags> | undefined {
  if (typeof __SURFACE_FLAGS__ === "undefined") return undefined;
  const embedded = __SURFACE_FLAGS__;
  if (!embedded || typeof embedded !== "object" || Array.isArray(embedded)) return undefined;
  const pick = <K extends keyof SurfaceFlags>(flag: K): SurfaceFlags[K] | undefined =>
    valid(REGISTRY[flag], embedded[flag]);
  // absent keys stay absent — a present-but-undefined flag would read as
  // "not embedded" and "explicitly cleared" at once.
  const composers = pick("composers");
  const transport = pick("transport");
  const seating = pick("seating");
  return {
    ...(composers !== undefined ? { composers } : {}),
    ...(transport !== undefined ? { transport } : {}),
    ...(seating !== undefined ? { seating } : {}),
  };
}

function readStored<T extends string>(spec: FlagSpec<T>): T | undefined {
  try {
    return valid(spec, window.localStorage.getItem(spec.storage));
  } catch { /* storage may be unavailable */ }
  return undefined;
}

function readMeta<T extends string>(spec: FlagSpec<T>): T | undefined {
  try {
    return valid(
      spec,
      document.querySelector(`meta[name="${spec.meta}"]`)?.getAttribute("content"),
    );
  } catch { /* document may be unavailable */ }
  return undefined;
}

/** Resolve every registered flag; each flag falls back independently. */
export function surfaceFlags(overrides?: Partial<SurfaceFlags>): SurfaceFlags {
  const embedded = embeddedSurfaceFlags();
  const resolve = <K extends keyof SurfaceFlags>(flag: K): SurfaceFlags[K] => {
    const spec = REGISTRY[flag];
    return valid(spec, overrides?.[flag])
      ?? readStored(spec)
      ?? readMeta(spec)
      ?? embedded?.[flag]
      ?? spec.fallback;
  };
  return {
    composers: resolve("composers"),
    transport: resolve("transport"),
    seating: resolve("seating"),
  };
}

/** Persist one flag where the reader's localStorage slot reads it. */
export function storeSurfaceFlag<K extends keyof SurfaceFlags>(
  flag: K,
  value: SurfaceFlags[K],
): void {
  try {
    window.localStorage.setItem(REGISTRY[flag].storage, value);
  } catch { /* storage may be unavailable */ }
}
