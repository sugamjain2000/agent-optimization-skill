import { ConsoleThemeSelector } from "../../cockpit/chrome/ConsoleTheme";
import { CueServiceWatermark } from "../../cockpit/chrome/CueServiceWatermark";
import { AgentSeatLock } from "../../cockpit/chrome/AgentSeatLock";

import { Button } from "@/baseline/components/ui/button";

import { useDemoCallerTurns } from "../../api/translationSync";
import { LiveAssistPanel } from "../../cockpit/assist/LiveAssistPanel";
import { AssistViewSelector } from "../../cockpit/assist/AssistViewSelector";
import { useAssistView } from "../../cockpit/assist/useAssistView";
import { CockpitGrid } from "../../cockpit/CockpitGrid";
import { ControlsPanel } from "../../cockpit/controls/ControlsPanel";
import { PresenterVoiceComposer } from "./PresenterVoiceComposer";
import { ServingRevisionLabel } from "../ServingRevisionLabel";
import { useLiveConsole, type LiveConsole } from "./useLiveConsole";

export function ConsoleApp({
  liveFactory = useLiveConsole,
}: {
  liveFactory?: () => LiveConsole;
}) {
  const live = liveFactory();
  const resolvedCallerTurns = useDemoCallerTurns(live.callerTurns);
  const { renderer, onRendererChange } = useAssistView();
  const liveCallActive = live.call !== null && !["complete", "failed", "declined", "expired"].includes(live.call.state);
  const replayBlocked = liveCallActive || live.starting || live.voice.resourcesHeld || live.voice.preparing;

  if (live.phase !== "ready") {
    return (
      <AgentSeatLock
        phase={live.phase}
        notice={live.notice}
        onTakeOver={live.takeOver}
        onRetry={live.retryBootstrap}
      />
    );
  }

  // Mount-time composition (spec: uim-connector-transport): the surface's
  // composers flag picks which text composers exist at all; a voice call hides
  // them because its transcript streams in the background.
  const composers = live.surface.composers;
  const composerPolicy = live.call?.modality === "voice" || composers === "none"
    ? { caller: "hidden" as const, agent: "hidden" as const }
    : composers === "agent-only"
      ? { caller: "hidden" as const, agent: "interactive" as const }
      : { caller: "interactive" as const, agent: "interactive" as const };
  // The mic-routing switch only exists for browser-microphone voice calls;
  // a phone leg carries its own audio and needs no local mic controls.
  const browserVoiceCall = live.call?.modality === "voice" && live.voice.active;
  const presenterAuthority = live.authority ? { ...live.authority, scheme: "presenter" as const } : null;

  return (
    <div className="h-dvh">
      <CockpitGrid
        assistPanelKey={renderer}
        chrome={live.chrome}
        provisionalTranscripts={live.voice.state.provisionalTranscripts}
        assist={live.assist}
        client={live.client}
        actions={live.actions}
        composerPolicy={composerPolicy}
        transcriptComposer={browserVoiceCall ? (
          <PresenterVoiceComposer
            beginSpeak={live.voice.beginSpeak}
            endSpeak={live.voice.endSpeak}
            ready={live.voice.state.ready}
            state={live.voice.state}
            callId={live.call?.callId}
            authority={presenterAuthority}
            callerTurns={resolvedCallerTurns}
            customerLanguage={live.customerLanguage}
          />
        ) : undefined}
        assistPanel={
          <LiveAssistPanel
            renderer={renderer}
            callId={live.call?.callId}
            authority={presenterAuthority}
            canInteract={live.replayReady || live.summaryAuthority}
            callStage={live.chrome.stage ?? undefined}
            assist={live.assist}
            onAsk={live.actions.onAsk}
            feedActions={live.actions}
            onGenerateSummary={live.actions.onGenerateSummary}
          />
        }
        translationCapable={live.translationCapable}
        translationActive={live.translationActive ?? false}
        customerLanguage={live.customerLanguage}
        onToggleTranslation={live.toggleTranslation}
        controls={(
          <ControlsPanel
            chrome={live.chrome}
            onStart={live.actions.onStart}
            onEnd={live.actions.onEnd}
            onReset={live.actions.onReset}
            startModality={live.selectedModality}
            onStartModalityChange={live.setSelectedModality}
            voiceAvailable={live.voiceAvailable}
            selectionDisabled={live.starting}
            audioTransport={live.surface.transport === "chooser" ? {
              value: live.selectedTransport,
              onChange: live.setSelectedTransport,
              phoneAvailable: live.telephonyAvailable,
              pairedAvailable: live.pairedAvailable,
              pairedSeating: live.surface.seating === "paired",
            } : undefined}
            voiceControls={browserVoiceCall ? {
              error: live.voice.state.errorMessage,
              recovery: live.voice.state.needsReconnect || live.voice.state.reconnecting ? {
                label: "Reconnect audio",
                pending: live.voice.preparing || live.voice.state.reconnecting,
                onRecover: () => void live.voice.reconnectVoice(),
              } : undefined,
            } : undefined}
          />
        )}
        header={
          <header className="flex flex-wrap items-center gap-3 border-b bg-card px-4 py-2">
            <h1 className="text-sm font-semibold">Agent Assist Demo Console</h1><ConsoleThemeSelector /><ServingRevisionLabel />
            <Button size="sm" variant="ghost" disabled={liveCallActive || !live.actions.onReset} onClick={live.actions.onReset}>Reset</Button>
            <AssistViewSelector renderer={renderer} onChange={onRendererChange} />
            <div className="flex items-center gap-2">
              {replayBlocked ? <Button size="sm" variant="outline" disabled aria-describedby="replay-transition-help">Companion Replay</Button>
                : <a className="text-xs text-primary underline underline-offset-4" href="/replay.html">Companion Replay</a>}
              {replayBlocked ? <span id="replay-transition-help" className="text-xs text-muted-foreground">End the live conversation before switching to Replay.</span> : null}
            </div>
            <a className="text-xs text-primary underline underline-offset-4" href="/join.html?view=backplane">
              Backplane
            </a>
            <span className="flex items-center gap-1 text-xs text-muted-foreground">
              Standalone presenter: {live.call?.modality ?? live.selectedModality}
            </span>
            {live.starting ? (
              <span className="text-xs text-muted-foreground">Starting conversation…</span>
            ) : null}
            {live.notice ? (
              <p role="alert" className="ml-auto text-xs text-muted-foreground">
                {live.notice}
              </p>
            ) : null}
            {live.retryPending ? (
              <Button size="sm" variant="outline" onClick={live.retryPending}>
                Retry last action
              </Button>
            ) : null}
          </header>
        }
        className="h-full"
      />
      <CueServiceWatermark callId={live.call?.callId ?? null} />
    </div>
  );
}
