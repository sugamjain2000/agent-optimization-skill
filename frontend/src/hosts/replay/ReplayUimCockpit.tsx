import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { mountUim, type UimHost } from "@gecx/companion-kit/uim";
import { CockpitView, type CockpitViewProps } from "../../cockpit/CockpitView";
import {
  ensureSameOriginG3markWrapper,
  patchCompanionMarkdownInjector,
} from "../../cockpit/assist/companionUi";
import { ReplayCallControls } from "../../cockpit/controls/ReplayCallControls";
import { setConsoleTheme, useConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { GuidedDemoControls } from "../guided/GuidedDemoControls";
import { useGuidedDemo, type GuidedDemoPlayback } from "../guided/useGuidedDemo";
import { Button } from "@/baseline/components/ui/button";
import { DisclaimerView } from "../../cockpit/chrome/DisclaimerView";
import type { ReplayArtifact } from "./replayApi";
import {
  fetchReplayUimSession,
  fetchReplayUimStatus,
  replayUimControl,
  type ReplayUimAction,
  type ReplayUimSession,
  type ReplayUimStatus,
} from "./uimApi";

const TOKEN_REFRESH_MS = 50 * 60 * 1000;

/** The real Google companion element mounted against the replay runtime's
 * notifier and local proxy — the same connector path a live call drives. */
function UimModule({ session, replayId }: { session: ReplayUimSession; replayId: string | null }) {
  const root = useRef<HTMLDivElement>(null);
  const host = useRef<UimHost | null>(null);
  const { theme } = useConsoleTheme();
  // The mount owns the element for the session's life; a later theme change
  // flows through host.update below, never a remount, so the mount effect
  // reads the current theme through a ref rather than depending on it. This
  // sync effect is declared first so it always runs before the mount does.
  const themeRef = useRef(theme);
  useEffect(() => {
    themeRef.current = theme;
  }, [theme]);
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const container = root.current;
    if (!container) return;
    ensureSameOriginG3markWrapper();
    const mounted = mountUim(container, {
      conversationProfileName: session.conversationProfile,
      notifierToken: session.token,
      conversationName: session.conversation,
      // voice channel is what parses the notifier's lifecycle and
      // new-message frames; chat leaves the module idle for this tape.
      channel: "voice",
      theme: themeRef.current,
      onThemeChange: setConsoleTheme,
      background: "var(--muted)",
      onStatus: (next, message) => {
        setStatus(next);
        setError(message);
      },
    });
    patchCompanionMarkdownInjector(container);
    const observer = new MutationObserver(() => {
      patchCompanionMarkdownInjector(container);
    });
    observer.observe(container, { childList: true, subtree: true });
    host.current = mounted;
    return () => {
      observer.disconnect();
      host.current = null;
      mounted.dispose();
    };
  }, [session]);

  useEffect(() => {
    host.current?.update({ theme });
  }, [theme]);

  // The connector token outlives a session by an hour; a long demo refreshes
  // it in place so the socket and proxy calls stay authorized.
  useEffect(() => {
    const timer = window.setInterval(() => {
      void fetchReplayUimSession(replayId)
        .then(next => host.current?.update({ notifierToken: next.token }))
        .catch(() => undefined);
    }, TOKEN_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [replayId]);

  return <section className="relative h-full min-h-0 min-w-0" data-testid="replay-uim-module">
    <div ref={root} className="h-full min-h-0 min-w-0" data-uim-status={status} />
    {status === "loading" ? (
      <p role="status" className="absolute inset-x-3 top-3 p-3 text-sm">Loading Agent Assist…</p>
    ) : null}
    {error ? (
      <p role="alert" className="absolute inset-x-3 top-3 z-10 rounded-lg border border-destructive/30 bg-card p-3 text-sm text-destructive">{error}</p>
    ) : null}
  </section>;
}

export interface ReplayUimCockpitViewProps
  extends Omit<CockpitViewProps, "chrome" | "assist" | "customer" | "customerVisible" | "assistPanel" | "assistPanelKey" | "controls" | "demoTarget" | "readOnly" | "composerPolicy" | "transcriptComposer" | "onSendTurn" | "provisionalTranscripts" | "transcriptScrollManaged" | "translationActive" | "className"> {
  artifact: ReplayArtifact;
  /** The recording cursor, from `useGuidedDemo(script, descriptor.initialPosition)`
   * in the host. Own it there when journey chrome needs the folded assist
   * state — a summary-gated End reads `playback.assist.summary` — the same
   * split `RecordingPlayerView` documents. */
  playback: GuidedDemoPlayback;
  /** Extra controls inside the transport's Options popover (demo selector, journey actions). */
  navigationExtra?: ReactNode;
  /** Consumer chrome rendered above the cockpit (journey controls, context
   * actions). */
  banner?: ReactNode;
  /** Applied to the outer wrapper, not the CockpitView grid. */
  className?: string | undefined;
}
export type ReplayUimCockpitProps = Omit<ReplayUimCockpitViewProps, "playback">;

/** The full cockpit on the UIM surface: CRM left, transcript centre, the real
 * Google module in the assist column. The guided transport steps the
 * recording's checkpoint fold and the module's tape together — one advance
 * drives both, since tape beat i is recording checkpoint i. */
export function ReplayUimCockpitView({ artifact, playback, navigationExtra, banner, className, ...view }: ReplayUimCockpitViewProps) {
  const { descriptor } = artifact;
  const replayId = descriptor.replayId ?? null;
  const initialPosition = playback.initialPosition;
  const [session, setSession] = useState<ReplayUimSession | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [status, setStatus] = useState<ReplayUimStatus | null>(null);
  const [epoch, setEpoch] = useState(0);
  const [pending, setPending] = useState(false);
  // A status response is stale if it was dispatched before or during a
  // control call — the control's own response is the authority then. The
  // seq captures the first case, midControl the second, so a late poll can
  // never walk the transcript back off the cursor the seek just set.
  const controlSeq = useRef(0);
  const pendingRef = useRef(false);
  const openingSync = useRef(false);
  const [loadedReplayId, setLoadedReplayId] = useState(replayId);
  if (loadedReplayId !== replayId) {
    setLoadedReplayId(replayId);
    setSession(null);
    setSessionError(null);
    setStatus(null);
  }

  useEffect(() => {
    openingSync.current = false;
    const controller = new AbortController();
    let live = true;
    fetchReplayUimSession(replayId, controller.signal)
      .then(next => { if (live) setSession(next); })
      .catch((failure: unknown) => {
        if (live) setSessionError(failure instanceof Error ? failure.message : "The UI-module session did not start.");
      });
    return () => { live = false; controller.abort(); };
  }, [replayId]);

  useEffect(() => {
    const controller = new AbortController();
    let live = true;
    const tick = async () => {
      const seq = controlSeq.current;
      const midControl = pendingRef.current;
      try {
        const next = await fetchReplayUimStatus(replayId, controller.signal);
        if (live && seq === controlSeq.current && !midControl) setStatus(next);
      } catch { /* The console keeps its last status while the service cycles. */ }
    };
    void tick();
    const timer = window.setInterval(tick, 800);
    return () => { live = false; controller.abort(); window.clearInterval(timer); };
  }, [replayId]);

  const beats = status?.beats ?? [];
  // Tape beat i is recording checkpoint i — the storyboard compiler and the
  // tape compiler enumerate the authored pack's beats in the same order.
  // beat.step is the first tape step of a beat, so the module has shown
  // checkpoint i only once the cursor reaches the beat's end: the next
  // beat's start, or the tape total for the last beat (whose trailing step
  // ends the conversation).
  const endOf = useCallback(
    (index: number) => (status?.beats ?? [])[index + 1]?.step ?? status?.total ?? 0,
    [status],
  );
  const stepFor = useCallback(
    (index: number) => (index < 0 ? 0 : endOf(index)),
    [endOf],
  );
  // The last checkpoint whose beat is fully delivered; null until the tape
  // has reported, so a late-loading status cannot drag the transcript back.
  const tapeIndex = status === null ? null : beats.reduce(
    (index, _beat, i) => (endOf(i) <= status.step ? i : index), -1);

  const act = useCallback(async (action: ReplayUimAction, step?: number) => {
    controlSeq.current += 1;
    pendingRef.current = true;
    setPending(true);
    try {
      const next = await replayUimControl(action, replayId, step);
      setStatus(next);
      // A rewind discards the module's rendered state; remount it so the
      // backend can re-deliver the surviving prefix to the fresh join.
      if (next.remount) setEpoch(value => value + 1);
    } catch {
      // A failed control call leaves the tape where it was; the chase below
      // walks the transcript back onto the tape's cursor.
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }, [replayId]);

  // One cursor: whichever side moved, the other converges. A playing tape
  // bumps tapeIndex on each poll and the transcript catches up checkpoint
  // by checkpoint; a rewind drops it and the transcript walks back. The
  // pending gate keeps an in-flight control call from fighting its own seek.
  useEffect(() => {
    if (tapeIndex === null || pending) return;
    if (playback.index < tapeIndex) playback.advance();
    else if (playback.index > initialPosition && playback.index > tapeIndex) playback.back();
  }, [tapeIndex, playback, pending, initialPosition]);

  // A pack that opens folded to checkpoint 0 (initialPosition 0) shows that
  // beat in the transcript; pull the fresh tape to the same boundary once.
  useEffect(() => {
    if (openingSync.current || status === null || status.playing || status.step !== 0 || pending) return;
    openingSync.current = true;
    const target = stepFor(initialPosition);
    // Defer past the effect body: act() sets state, and consumers lint
    // vendored source under react-hooks/set-state-in-effect.
    if (target > 0) queueMicrotask(() => void act("seek", target));
  }, [status, pending, initialPosition, stepFor, act]);

  const advance = () => {
    const target = playback.index + 1;
    if (target >= playback.total) return;
    playback.advance();
    if (status !== null) void act("seek", stepFor(target));
  };
  const back = () => {
    const target = playback.index - 1;
    if (target < initialPosition) return;
    playback.back();
    if (status !== null) void act("seek", stepFor(target));
  };
  const restart = () => {
    playback.restart();
    if (status !== null) void act("seek", stepFor(initialPosition));
  };

  const controls = <ReplayCallControls events={playback.events}>
    <GuidedDemoControls
      mode="replay"
      inCallPanel
      index={playback.index}
      initialPosition={initialPosition}
      total={playback.total}
      title={playback.checkpoint?.title ?? "Opening context"}
      error={playback.error}
      onBack={back}
      onAdvance={advance}
      onRestart={restart}
      extra={<>
        <Button variant="ghost" size="sm" disabled={pending || status?.finished} onClick={() => void act(status?.playing ? "pause" : "play")}>
          {status?.playing ? "Pause tape" : "Play tape"}
        </Button>
        {navigationExtra}
      </>}
    />
  </ReplayCallControls>;

  return <div className={className ?? "flex min-h-0 flex-1 flex-col"} aria-label="Replay UI module">
    {banner}
    <CockpitView
      {...view}
      chrome={playback.chrome}
      assist={playback.assist}
      customer={descriptor.customerCard}
      customerVisible
      controls={controls}
      footer={view.footer ?? (descriptor.disclaimer ? (
        <footer className="border-t bg-card px-4 py-1.5 text-overline text-muted-foreground"><DisclaimerView disclaimer={descriptor.disclaimer} /></footer>
      ) : undefined)}
      demoTarget={playback.error ? undefined : playback.checkpoint?.target}
      readOnly
      composerPolicy={{ caller: "readonly", agent: "readonly" }}
      className="min-h-0 flex-1"
      assistPanelKey={`${session?.conversation ?? "connecting"}:${epoch}`}
      assistPanel={session ? (
        <UimModule key={`${session.conversation}:${epoch}`} session={session} replayId={replayId} />
      ) : (
        <div className="grid h-full place-items-center p-6">
          <p role={sessionError ? "alert" : "status"} className={sessionError ? "text-sm text-destructive" : "text-sm"}>
            {sessionError ?? "Loading Agent Assist…"}
          </p>
        </div>
      )}
    />
  </div>;
}

/** Self-contained form for hosts that do not keep journey state above the
 * player: the cursor lives here. Consumers that do keep it mount
 * `ReplayUimCockpitView` with their own `useGuidedDemo` value instead. */
export function ReplayUimCockpit({ artifact, ...props }: ReplayUimCockpitProps) {
  const playback = useGuidedDemo(artifact.script, artifact.descriptor.initialPosition);
  return <ReplayUimCockpitView artifact={artifact} playback={playback} {...props} />;
}
