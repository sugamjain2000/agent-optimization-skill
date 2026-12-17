import { setConsoleTheme, useConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
// The demo portal: the full production cockpit at viewport size with a
// director bar above it. Every director button injects real
// companion_event_v1 envelopes, so a full click-through exercises the
// exact rendering path the live console uses; the bar itself is demo
// chrome and ships only in this host (the customer host is index.html).
import { useEffect, useState } from "react";

import { cn } from "@/baseline/lib/utils";

import { LiveAssistPanel } from "../../cockpit/assist/LiveAssistPanel";
import { AssistViewSelector } from "../../cockpit/assist/AssistViewSelector";
import { useAssistView } from "../../cockpit/assist/useAssistView";
import { CockpitGrid } from "../../cockpit/CockpitGrid";
import { RecordingPlayerView } from "../../hosts/guided/RecordingPlayer";
import { DisclaimerView } from "../../cockpit/chrome/DisclaimerView";
import { useDemoDirector } from "./useDemoDirector";
import { useDirectorRecording } from "./useDirectorRecording";

function BarButton({
  label,
  onClick,
  active = false,
  unsupported,
  disabled: forceDisabled,
  disabledReason,
}: {
  label: string;
  onClick: () => void;
  active?: boolean;
  /** Why this control has nowhere to land; disables and explains it. */
  unsupported?: string;
  /** Forces the button off regardless of the UIM caveats below — used
   * while a recording replay owns the cockpit instead of this button's
   * live client. */
  disabled?: boolean;
  disabledReason?: string;
}) {
  // While Google's module is the assist panel, controls it cannot receive
  // at all are disabled rather than left to click into nothing. Controls
  // that land only in part stay live and carry the caveat.
  const { renderer } = useAssistView();
  const uim = renderer === "uim";
  const reason = forceDisabled ? disabledReason : (unsupported ?? (uim ? UNSUPPORTED_BY_UIM[label] : undefined));
  const caveat = uim ? PARTIAL_UNDER_UIM[label] : undefined;
  return (
    <button
      type="button"
      onClick={onClick}
      data-on={active}
      data-partial={caveat != null}
      disabled={forceDisabled || reason != null}
      title={reason ?? caveat}
      className={cn(
        "rounded-md border px-2 py-0.5 text-xs whitespace-nowrap",
        "hover:bg-muted data-[on=true]:bg-primary data-[on=true]:text-primary-foreground",
        "disabled:cursor-not-allowed disabled:border-dashed disabled:bg-transparent",
        "disabled:text-muted-foreground/50 disabled:line-through disabled:hover:bg-transparent",
        "data-[partial=true]:border-dashed data-[partial=true]:text-muted-foreground",
      )}
    >
      {label}
    </button>
  );
}

/**
 * Controls with no counterpart in Google's UI module, and why. Applies only
 * while that module is the assist panel — against the console's own panel
 * every one of these works.
 *
 * Derived in docs/reference/google-ui-modules/; sentiment and translation are decoded from the
 * wire by the module and then never rendered, which no amount of pushing
 * changes.
 */
const UNSUPPORTED_BY_UIM: Record<string, string> = {
  Sentiment:
    "No counterpart: the UI module decodes sentiment on a message but never renders it.",
  Translation:
    "No counterpart: the UI module decodes translation suggestions but never renders them.",
  Status: "No counterpart: the UI module has no status-notice surface.",
  Gate: "No counterpart: its confirmation dialog is client-only with fixed copy, and nothing on the wire triggers one.",
};

/**
 * Controls that still do something useful against the UI module but land
 * only in part. Left enabled — disabling them would remove working
 * behaviour — and annotated so the gap is visible before a demo, not
 * during one.
 */
const PARTIAL_UNDER_UIM: Record<string, string> = {
  "Start voice":
    "Partial: the conversation state lands, but the module captures its own microphone and ignores participant media.",
  "Fail call":
    "Partial: the conversation state lands, but the failure status has no surface.",
  "Fail tool":
    "Partial: the wire carries no tool error state — the module derives one from a run it performed itself.",
  Replies:
    "Partial: replies fold into a guidance card rather than arriving as their own surface.",
};

function BarGroup({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-1">
      <span className="text-overline font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </span>
      {children}
    </div>
  );
}

export function DemoPortalApp() {
  const director = useDemoDirector();
  const recording = useDirectorRecording();
  const { renderer, onRendererChange } = useAssistView();
  const { dark } = useConsoleTheme();
  const setDark = (next: (value: boolean) => boolean) => setConsoleTheme(next(dark) ? "dark" : "light");
  const [replyDraft, setReplyDraft] = useState<{ text: string; nonce: string }>();
  const [gecx, setGecx] = useState(true);
  const cockpitActions = {
    ...director.actions,
    // The panel's own lifecycle buttons drive the director too.
    onStart: director.startText,
    onEnd: director.endConversation,
    onReset: () => { setReplyDraft(undefined); director.reset(); },
    replyDraft,
    onUseReply: director.chrome.modality === "voice" ? undefined : (_id: string | undefined, text: string) => setReplyDraft({ text, nonce: crypto.randomUUID() }),
    onSendTurn: (role: "end_user" | "human_agent", text: string) => { director.sendTurn(role, text); if (role === "human_agent") setReplyDraft(undefined); },
  };
  // A loaded recording owns the cockpit (read-only replay); the ad hoc
  // buttons above all target `director.client`, a separate hidden
  // conversation, so they are disabled rather than silently no-op.
  const REASON = "A recording is loaded — unload it to use ad hoc injection.";

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", dark);
    root.classList.toggle("gecx", gecx && !dark);
    root.classList.toggle("gecx-dark", gecx && dark);
    return () => root.classList.remove("dark", "gecx", "gecx-dark");
  }, [dark, gecx]);

  return (
    <div className="grid h-dvh grid-rows-[auto_minmax(0,1fr)] bg-background text-foreground">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b bg-muted/40 px-3 py-1.5">
        <span
          className={cn(
            "rounded-sm bg-warning/20 px-1.5 py-0.5 font-mono text-overline font-semibold",
            "tracking-wide uppercase",
          )}
        >
          Demo director
        </span>
        <BarGroup label="Call">
          <BarButton label="Start text" onClick={director.startText} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Start voice" onClick={director.startVoice} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="End" onClick={director.endConversation} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Fail call" onClick={director.failConversation} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Reset demo" onClick={director.reset} disabled={recording.available} disabledReason={REASON} />
        </BarGroup>
        <AssistViewSelector renderer={renderer} onChange={onRendererChange} />
        <BarGroup label="Turns">
          <BarButton label="Caller" onClick={director.callerTurn} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Agent" onClick={director.agentTurn} disabled={recording.available} disabledReason={REASON} />
          <BarButton
            label="Translation"
            active={director.translationMode}
            onClick={() => director.setTranslationMode(!director.translationMode)}
            disabled={recording.available}
            disabledReason={REASON}
          />
        </BarGroup>
        <BarGroup label="Assist">
          <BarButton label="Guidance" onClick={director.pushGuidance} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Replies" onClick={director.pushSmartReplies} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Sentiment" onClick={director.pushSentiment} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Status" onClick={director.pushStatus} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Summary" onClick={director.pushSummary} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Workflow" onClick={director.advanceWorkflow} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Gate" onClick={director.pushGate} disabled={recording.available} disabledReason={REASON} />
        </BarGroup>
        <BarGroup label="Tools">
          <BarButton label="Run tool" onClick={director.runTool} disabled={recording.available} disabledReason={REASON} />
          <BarButton label="Fail tool" onClick={director.failTool} disabled={recording.available} disabledReason={REASON} />
        </BarGroup>
        <BarGroup label="Reactive">
          <BarButton label="Operator asks" onClick={director.operatorAsks} disabled={recording.available} disabledReason={REASON} />
        </BarGroup>
        <BarGroup label="Recording">
          {recording.available ? (
            <>
              <BarButton label="Back" onClick={recording.back} disabled={recording.index === 0} />
              <span className="text-xs text-muted-foreground">{recording.index + 1} / {recording.total}</span>
              <BarButton label="Advance" onClick={recording.advance} disabled={recording.index >= recording.total - 1} />
              <BarButton label="Unload recording" onClick={recording.unload} />
            </>
          ) : (
            <BarButton label={recording.loading ? "Loading…" : "Load recording"} onClick={recording.load} />
          )}
          {recording.error ? <span role="alert" className="text-xs text-destructive">{recording.error}</span> : null}
        </BarGroup>
        <div className="ml-auto flex items-center gap-1">
          <BarButton label="GECX" active={gecx} onClick={() => setGecx((value) => !value)} />
          <BarButton label="Dark" active={dark} onClick={() => setDark((value) => !value)} />
        </div>
      </header>
      {recording.replay ? <RecordingPlayerView playback={recording.replay}
        customer={recording.package?.customerCard ?? { fields: [], activity: [] }} customerVisible
        hideNavigation
        header={<header className="border-b bg-card px-4 py-2 text-sm font-semibold">Companion Replay</header>}
        controls={<p className="p-4 text-sm">Explore this recorded conversation using the director controls.</p>}
        footer={<footer className="border-t bg-card px-4 py-1.5 text-overline text-muted-foreground"><DisclaimerView disclaimer={recording.package?.brand.disclaimer ?? ""} /></footer>}
      /> : <CockpitGrid
        assistPanelKey={renderer}
        chrome={director.chrome} assist={director.assist} client={director.client} actions={cockpitActions}
        composerPolicy={director.chrome.modality === "voice" ? { caller: "hidden", agent: "hidden" } : undefined}
        assistPanel={<LiveAssistPanel renderer={renderer} assist={director.assist}
          onAsk={cockpitActions.onAsk}
          feedActions={cockpitActions} onGenerateSummary={cockpitActions.onGenerateSummary} />}
        translationActive={director.translationMode} className="min-h-0"
      />}

    </div>
  );
}
