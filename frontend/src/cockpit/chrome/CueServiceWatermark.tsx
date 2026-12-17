import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

type AssistSource = "replay" | "cues" | "live" | "synthetic";

export interface CueRuleSummary {
  id: string;
  label: string;
  word: string;
  speaker: "caller" | "agent" | "reactive" | "any";
  prompt?: string | null;
  afterRuleId?: string | null;
  fired: boolean;
}

export interface CueBundleSummary {
  bundleId: string;
  displayName: string;
  description: string;
  recommendedMode?: AssistSource;
  supportedModes?: AssistSource[];
  ruleCount: number;
}

export interface CueServiceState {
  enabled: boolean;
  activeBundleId: string;
  availableBundles: CueBundleSummary[];
  activeRules: CueRuleSummary[];
  firedRuleIds: string[];
}

interface DocumentPictureInPictureApi {
  requestWindow(options?: { width?: number; height?: number }): Promise<Window>;
}

const PRESENTER_CUES_STORAGE_KEY = "gecx.presenter.cues.visible";

function readInitialVisibility(defaultOpen?: boolean): boolean {
  if (defaultOpen !== undefined) return defaultOpen;
  if (typeof window === "undefined") return false;
  try {
    const params = new URLSearchParams(window.location.search);
    const presenterParam = params.get("presenter") ?? params.get("cues");
    if (presenterParam === "1" || presenterParam === "true") {
      window.sessionStorage.setItem(PRESENTER_CUES_STORAGE_KEY, "1");
      return true;
    }
    if (presenterParam === "0" || presenterParam === "false") {
      window.sessionStorage.removeItem(PRESENTER_CUES_STORAGE_KEY);
      return false;
    }
    return window.sessionStorage.getItem(PRESENTER_CUES_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function getDocumentPictureInPicture(): DocumentPictureInPictureApi | null {
  if (typeof window === "undefined") return null;
  const candidate = (window as Window & { documentPictureInPicture?: DocumentPictureInPictureApi })
    .documentPictureInPicture;
  return candidate && typeof candidate.requestWindow === "function" ? candidate : null;
}

/**
 * Opt-in presenter cue HUD (`?presenter=1` or `Ctrl+Shift+K`).
 * Hidden by default so audience-shared Agent Desktop tabs never leak cue
 * bundles, with optional Document Picture-in-Picture pop-out support.
 */
export function CueServiceWatermark({
  callId,
  defaultOpen,
}: {
  callId?: string | null | undefined;
  defaultOpen?: boolean | undefined;
}) {
  const [visible, setVisible] = useState<boolean>(() => readInitialVisibility(defaultOpen));
  const [state, setState] = useState<CueServiceState | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pipContainer, setPipContainer] = useState<HTMLElement | null>(null);
  const pipWindowRef = useRef<Window | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const updateVisibility = useCallback((next: boolean) => {
    setVisible(next);
    if (!next) {
      setMenuOpen(false);
      pipWindowRef.current?.close();
      pipWindowRef.current = null;
      setPipContainer(null);
    }
    try {
      if (next) {
        window.sessionStorage.setItem(PRESENTER_CUES_STORAGE_KEY, "1");
      } else {
        window.sessionStorage.removeItem(PRESENTER_CUES_STORAGE_KEY);
      }
    } catch {
      // Ignore storage quota / privacy mode errors
    }
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setVisible((prev) => {
          const next = !prev;
          try {
            if (next) {
              window.sessionStorage.setItem(PRESENTER_CUES_STORAGE_KEY, "1");
            } else {
              window.sessionStorage.removeItem(PRESENTER_CUES_STORAGE_KEY);
            }
          } catch {
            // Ignore storage errors
          }
          if (!next) {
            setMenuOpen(false);
            pipWindowRef.current?.close();
            pipWindowRef.current = null;
            setPipContainer(null);
          }
          return next;
        });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    return () => {
      pipWindowRef.current?.close();
      pipWindowRef.current = null;
    };
  }, []);

  const querySuffix = callId ? `?callId=${encodeURIComponent(callId)}` : "";

  const fetchState = useCallback(async () => {
    try {
      const res = await fetch(`/api/v1/cues/state${querySuffix}`, {
        headers: { Accept: "application/json" },
      });
      if (!res.ok) return;
      const data = (await res.json()) as CueServiceState;
      setState(data);
    } catch {
      // Silent fail if backend route is unavailable
    }
  }, [querySuffix]);

  useEffect(() => {
    if (!visible) return;
    void fetchState();
  }, [visible, fetchState]);

  useEffect(() => {
    if (!visible || (!state?.enabled && !menuOpen && !pipContainer)) return;
    const timer = window.setInterval(() => {
      void fetchState();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [visible, state?.enabled, menuOpen, pipContainer, fetchState]);

  useEffect(() => {
    if (!menuOpen || pipContainer) return;
    function handleOutsideClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [menuOpen, pipContainer]);

  const mutate = useCallback(
    async (url: string, init?: RequestInit) => {
      if (busy) return;
      setBusy(true);
      try {
        const res = await fetch(url, init);
        if (res.ok) {
          setState((await res.json()) as CueServiceState);
        }
      } finally {
        setBusy(false);
      }
    },
    [busy],
  );

  const toggleEnabled = () => {
    if (!state) return;
    return mutate(`/api/v1/cues/state${querySuffix}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: !state.enabled }),
    });
  };

  const selectBundle = (bundleId: string) =>
    mutate(`/api/v1/cues/state${querySuffix}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ activeBundleId: bundleId }),
    });

  const triggerRule = (ruleId: string) =>
    mutate(`/api/v1/cues/trigger/${encodeURIComponent(ruleId)}${querySuffix}`, {
      method: "POST",
    });

  const resetRules = () =>
    mutate(`/api/v1/cues/reset${querySuffix}`, {
      method: "POST",
    });

  const openPopout = async () => {
    const pipApi = getDocumentPictureInPicture();
    if (!pipApi) return;
    try {
      const pipWin = await pipApi.requestWindow({ width: 320, height: 380 });
      pipWindowRef.current = pipWin;
      pipWin.document.documentElement.className = document.documentElement.className;
      pipWin.document.body.className = "bg-background text-foreground p-2";
      for (const sheet of Array.from(document.querySelectorAll('link[rel="stylesheet"], style'))) {
        pipWin.document.head.appendChild(sheet.cloneNode(true));
      }
      const mountNode = pipWin.document.createElement("div");
      pipWin.document.body.appendChild(mountNode);
      pipWin.addEventListener("pagehide", () => {
        pipWindowRef.current = null;
        setPipContainer(null);
      });
      setMenuOpen(true);
      setPipContainer(mountNode);
    } catch {
      // Ignore user cancellation
    }
  };

  if (!visible || !state) return null;

  const firedSet = new Set(state.firedRuleIds);
  const activeBundleSummary = state.availableBundles.find(
    (b) => b.bundleId === state.activeBundleId,
  );
  const nextUnfiredRule = state.activeRules.find((r) => !(r.fired || firedSet.has(r.id)));
  const canPopout = getDocumentPictureInPicture() !== null && !pipContainer;

  const drawerContent = (
    <div
      className={
        pipContainer
          ? "w-full rounded-lg border bg-card p-2.5 font-mono text-xs text-foreground"
          : "mb-1.5 w-72 rounded-lg border bg-card p-2.5 text-foreground shadow-(--elevation-overlay)"
      }
      role="dialog"
      aria-label="cueService quick pick"
    >
      <div className="mb-1.5 flex items-center justify-between border-b pb-1">
        <span className="font-semibold text-muted-foreground">
          bundles
          {activeBundleSummary?.recommendedMode
            ? ` (${activeBundleSummary.recommendedMode})`
            : ""}
        </span>
        <div className="flex items-center gap-1">
          {canPopout ? (
            <button
              type="button"
              data-testid="cue-service-popout"
              onClick={() => void openPopout()}
              className="rounded px-1 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
              title="Pop out presenter cues into a separate window"
            >
              [pop-out]
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => void resetRules()}
            className="rounded px-1 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
            title="Reset fired rules for this call"
          >
            [reset]
          </button>
        </div>
      </div>
      <div className="space-y-0.5">
        {state.availableBundles.map((bundle) => {
          const selected = bundle.bundleId === state.activeBundleId;
          return (
            <button
              key={bundle.bundleId}
              type="button"
              onClick={() => void selectBundle(bundle.bundleId)}
              className={`flex w-full items-center justify-between rounded px-1.5 py-0.5 text-left ${
                selected
                  ? "bg-muted font-semibold text-foreground"
                  : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
              }`}
            >
              <span className="truncate">{bundle.bundleId}</span>
              <span className="text-xs opacity-70">{bundle.ruleCount}w</span>
            </button>
          );
        })}
      </div>

      {state.activeRules.length > 0 ? (
        <>
          <div className="mt-2 mb-1 border-t pt-1 font-semibold text-muted-foreground">
            words (click to fire)
          </div>
          <div className="max-h-44 space-y-0.5 overflow-y-auto">
            {state.activeRules.map((rule) => {
              const fired = rule.fired || firedSet.has(rule.id);
              const isNext = nextUnfiredRule?.id === rule.id;
              const speakerBadge = rule.speaker === "any" ? "*" : rule.speaker[0];
              return (
                <button
                  key={rule.id}
                  type="button"
                  onClick={() => void triggerRule(rule.id)}
                  className={`flex w-full flex-col rounded px-1.5 py-0.5 text-left hover:bg-muted ${
                    isNext ? "bg-muted/50 text-foreground" : "text-muted-foreground"
                  }`}
                  title={rule.prompt || rule.label || `Trigger ${rule.word}`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="truncate">
                      {fired ? "✓ " : isNext ? "▶ " : "○ "}
                      <span className={fired ? "line-through opacity-60" : ""}>{rule.word}</span>
                    </span>
                    <span className="text-xs opacity-60">{speakerBadge}</span>
                  </div>
                  {rule.prompt && !fired ? (
                    <span className="truncate pl-3 text-xs text-muted-foreground">
                      {rule.prompt}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </>
      ) : null}
    </div>
  );

  return (
    <>
      {pipContainer ? createPortal(drawerContent, pipContainer) : null}
      <div
        ref={containerRef}
        className="fixed bottom-1.5 left-3 z-50 rounded-md border bg-card/95 px-2 py-1 font-mono text-xs text-muted-foreground shadow-(--elevation-raised) transition-colors select-none hover:text-foreground"
        data-testid="cue-service-watermark"
      >
        {menuOpen && !pipContainer ? drawerContent : null}

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => void toggleEnabled()}
            className="cursor-pointer hover:underline focus:outline-none"
            title={
              state.enabled
                ? "cueService active (upstream Pub/Sub suggestions muted). Click to turn OFF."
                : "cueService inactive (standard live suggestions). Click to turn ON."
            }
          >
            cueService ={" "}
            <span className={state.enabled ? "font-semibold text-primary" : ""}>
              {state.enabled ? "ON" : "OFF"}
            </span>
          </button>
          <span>·</span>
          <button
            type="button"
            onClick={() => setMenuOpen((prev) => !prev)}
            className="cursor-pointer hover:underline focus:outline-none"
            title="Click to switch keyword bundle or manually trigger rules"
          >
            [{state.activeBundleId}]
          </button>
          <span>·</span>
          <button
            type="button"
            aria-label="Hide presenter cues"
            onClick={() => updateVisibility(false)}
            className="cursor-pointer text-muted-foreground hover:text-foreground hover:underline focus:outline-none"
            title="Hide presenter HUD (Ctrl+Shift+K to reopen)"
          >
            [hide]
          </button>
        </div>
      </div>
    </>
  );
}
