import { useEffect, useRef, useState, type ReactNode } from "react";
import { resolveCompanionUi, type CompanionUiMode } from "../../cockpit/assist/companionUi";
import { panelClass } from "../../cockpit/chrome/primitives";
import { tid } from "../../cockpit/testids";
import { Button } from "@/baseline/components/ui/button";
import { Select } from "@/baseline/components/ui/select";
import { RecordingPlayer } from "../guided/RecordingPlayer";
import { PresentationPlayer } from "./presentation/PresentationPlayer";
import { ReplayUimCockpit, type ReplayUimCockpitProps } from "./ReplayUimCockpit";
import { loadReplayArtifact, loadReplayLibrary, type ReplayArtifact, type ReplayLibrary } from "./replayApi";
import { fetchReplayUimStatus } from "./uimApi";

const LOAD_TIMEOUT_MS = 30_000;

type LoadState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; artifact: ReplayArtifact };

/** The vendored replay engine (consumer-contract, "Load orchestration"):
 * library fetch, artifact load, the UIM-runtime probe, the demo selector,
 * named errors and retry are all owned here. A consumer supplies content (the
 * compiled packs its service compiles) and inputs (the declared slots); it
 * never writes its own probe, selector or retry loop. */
export interface ReplaySurfaceProps
  extends Omit<ReplayUimCockpitProps, "artifact" | "navigationExtra"> {
  /** Explicit renderer pin; unset resolves the `gecx:companion-ui`
   * permutation — this prop is the host-override tier of the surface
   * resolution order. The React cockpit ships dormant in every consumer for
   * exactly the contingency where the module must be swapped by redeploy. */
  companionUi?: CompanionUiMode;
  /** Extra controls inside the transport's Options popover, rendered after
   * the vendored demo selector. */
  navigationExtra?: ReactNode;
  /** Consumer remount key — e.g. a journey's conversation id. A new value
   * remounts the cockpit with fresh replay state. */
  sessionKey?: string;
}

export function ReplaySurface({ companionUi, navigationExtra, sessionKey, banner, className, ...view }: ReplaySurfaceProps) {
  const renderer = resolveCompanionUi(companionUi);
  const [attempt, setAttempt] = useState(0);
  const [selection, setSelection] = useState<string>();
  const [library, setLibrary] = useState<ReplayLibrary | null>(null);
  const libraryCache = useRef<ReplayLibrary | null>(null);
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  // Playback vs step-through is a mode of the React surface, not a renderer
  // choice — the renderer itself is the companion-ui permutation.
  const [mode, setMode] = useState<"playback" | "steps">("playback");

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    const timer = window.setTimeout(() => {
      current = false;
      controller.abort();
      setState({ kind: "error", message: "The Replay service did not respond in time. Retry loading the selected recording." });
    }, LOAD_TIMEOUT_MS);
    void (async () => {
      const available = libraryCache.current ?? await loadReplayLibrary(controller.signal);
      if (!current) return;
      libraryCache.current = available;
      setLibrary(available);
      const selected = available.demos.find(demo => demo.replayId === (selection ?? available.defaultReplayId));
      if (!selected) throw new Error("The selected replay is not included in this build. Choose another replay.");
      // "Missing runtime": on the UIM surface the replay UIM runtime is a
      // hard requirement — its absence is a named load error, never a
      // silent swap to the React renderer.
      const [artifact] = await Promise.all([
        loadReplayArtifact(controller.signal, selected),
        renderer === "uim"
          ? fetchReplayUimStatus(selected.replayId ?? null, controller.signal).catch(() => {
              throw new Error("The Google UI module replay runtime is not composed in this build.");
            })
          : Promise.resolve(null),
      ]);
      if (!current) return;
      setState({ kind: "ready", artifact });
    })().catch((error: unknown) => {
      if (current) setState({ kind: "error", message: error instanceof Error ? error.message : "The Replay service is unavailable." });
    }).finally(() => clearTimeout(timer));
    return () => { current = false; clearTimeout(timer); controller.abort(); };
  }, [attempt, selection, renderer]);

  const choose = (id: string) => {
    setState({ kind: "loading" });
    setMode("playback");
    if (selection === id) setAttempt(value => value + 1);
    else setSelection(id);
  };

  const demos = (library?.demos ?? []).flatMap(demo =>
    demo.replayId ? [{ replayId: demo.replayId, displayName: demo.displayName }] : []);
  const loadedId = state.kind === "ready" ? state.artifact.descriptor.replayId : undefined;
  const demoSelector = demos.length > 1 ? <label className="flex items-center gap-2 text-xs">Replay demo
    <Select aria-label="Replay demo" value={loadedId ?? selection ?? library?.defaultReplayId ?? ""}
      onChange={event => choose(event.target.value)} className="h-auto min-w-0 flex-1 px-2 py-1">
      {demos.map(demo => <option key={demo.replayId} value={demo.replayId}>{demo.displayName} · {demo.replayId.slice(0, 8)}</option>)}
    </Select>
  </label> : null;

  if (state.kind !== "ready") return <section data-testid={tid.replayStatus} data-replay-state={state.kind} className="grid min-h-0 flex-1 place-items-center p-6" aria-label="Replay loading">
    <div className={`${panelClass} w-full max-w-lg p-6`}>
      <h1 className="text-lg font-semibold">Companion Replay</h1>
      {state.kind === "loading" ? <p role="status" className="mt-4 text-sm">Loading the selected recording…</p> : <>
        <p role="alert" className="mt-4 text-sm text-destructive">{state.message}</p>
        <Button className="my-4" onClick={() => { libraryCache.current = null; setState({ kind: "loading" }); setAttempt(value => value + 1); }}>Retry Replay loading</Button>
        {demoSelector}
      </>}
    </div>
  </section>;

  const { descriptor, script } = state.artifact;
  const mountKey = `${descriptor.artifactId}${sessionKey ? `:${sessionKey}` : ""}`;
  const extras = <>
    {demoSelector}
    {descriptor.description ? <p className="text-xs text-muted-foreground">{descriptor.description}</p> : null}
    {navigationExtra}
  </>;

  if (renderer === "uim") return (
    <ReplayUimCockpit key={mountKey} artifact={state.artifact} navigationExtra={extras}
      banner={banner} className={className} {...view} />
  );

  const presentation = mode === "playback" ? descriptor.presentation : undefined;
  return <div className={className ?? "flex min-h-0 flex-1 flex-col"}>
    {banner}
    {presentation && descriptor.replayId ? (
      <PresentationPlayer key={mountKey} customer={descriptor.customerCard} customerVisible welcome={descriptor.welcome}
        {...view} script={script} presentation={presentation}
        replayId={descriptor.replayId} displayName={descriptor.displayName} description={descriptor.description}
        demoItems={demos} onSelectDemo={choose} onModeChange={() => setMode("steps")} />
    ) : (
      <RecordingPlayer key={mountKey} customer={descriptor.customerCard} customerVisible welcome={descriptor.welcome}
        {...view} script={script} initialPosition={descriptor.initialPosition} navigationMode="replay"
        navigationExtra={<>
          {extras}
          {descriptor.presentation ? <Button variant="ghost" size="sm" onClick={() => setMode("playback")}>Playback view</Button> : null}
        </>} />
    )}
  </div>;
}
