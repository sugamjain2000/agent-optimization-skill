import { ConsoleThemeSelector } from "../../cockpit/chrome/ConsoleTheme";
import { CueServiceWatermark } from "../../cockpit/chrome/CueServiceWatermark";
import { Headphones, MessageSquare, Mic, MicOff, PhoneOff, RotateCcw, Volume2 } from "lucide-react";

import { Button } from "@/baseline/components/ui/button";
import { cn } from "@/baseline/lib/utils";

import { LiveAssistPanel } from "../../cockpit/assist/LiveAssistPanel";
import { AssistViewSelector } from "../../cockpit/assist/AssistViewSelector";
import { useAssistView } from "../../cockpit/assist/useAssistView";
import { CockpitGrid } from "../../cockpit/CockpitGrid";
import { EmptyState, panelClass, PanelHeader, StatBox, StatusChip } from "../../cockpit/chrome/primitives";
import { TranscriptPanel } from "../../cockpit/transcript/TranscriptPanel";
import { useVoiceCall, type VoiceCallViewState } from "../../media/useVoiceCall";
import type { RoomAccessClient, RoomRole } from "./roomApi";
import type { RoomEntryController } from "./useRoomEntry";
import { usePairedConversation, type KitClientFactory } from "./usePairedConversation";
import { ServingRevisionLabel } from "../ServingRevisionLabel";

function LiveFooter({
  sequence,
  isVoice,
  voiceState,
}: {
  sequence: number;
  isVoice: boolean;
  voiceState?: VoiceCallViewState | undefined;
}) {
  return (
    <footer className="flex items-center gap-3 border-t bg-card px-4 py-1.5 text-overline text-muted-foreground">
      <span>
        {isVoice
          ? `Signed paired voice · Audio: ${voiceState?.localConnection ?? "connecting"}`
          : "Signed paired text conversation"}
      </span>
      <span className="ml-auto font-mono">companion_event_v1 · {sequence} events</span>
    </footer>
  );
}

function CallControls({
  entry,
  retryAssist,
  isVoice,
  voiceState,
  onToggleMute,
  onReconnectAudio,
  onEnableAudio,
}: {
  entry: RoomEntryController;
  retryAssist: (() => void) | null;
  isVoice: boolean;
  voiceState?: VoiceCallViewState | undefined;
  onToggleMute?: (() => void) | undefined;
  onReconnectAudio?: (() => Promise<void>) | undefined;
  onEnableAudio?: (() => Promise<void>) | undefined;
}) {
  return (
    <section className="flex h-full flex-col gap-3 p-3" aria-label="Paired call controls">
      <div className="flex gap-2">
        <StatBox label="Stage" value={entry.call?.state ?? "Unavailable"} />
        <StatBox label="Mode" value={isVoice ? "Voice" : "Text"} />
      </div>

      {isVoice && voiceState ? (
        <div className="flex flex-col gap-2 rounded-lg border bg-muted/50 p-2.5 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-muted-foreground">Local Audio</span>
            <span className="font-medium capitalize">{voiceState.localConnection}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-muted-foreground">Peer Audio</span>
            <span className="font-medium capitalize">
              {voiceState.peerMuted ? "Muted" : voiceState.peerConnection}
            </span>
          </div>
          {onToggleMute ? (
            <Button
              size="sm"
              variant={voiceState.muted ? "secondary" : "outline"}
              onClick={onToggleMute}
            >
              {voiceState.muted ? <MicOff className="size-3.5" /> : <Mic className="size-3.5" />}
              {voiceState.muted ? "Unmute mic" : "Mute mic"}
            </Button>
          ) : null}
          {voiceState.needsReconnect && onReconnectAudio ? (
            <Button size="sm" variant="outline" onClick={() => void onReconnectAudio()}>
              Reconnect audio
            </Button>
          ) : null}
          {voiceState.playbackBlocked && onEnableAudio ? (
            <Button size="sm" variant="outline" onClick={() => void onEnableAudio()}>
              <Volume2 className="size-3.5" />
              Enable speaker
            </Button>
          ) : null}
        </div>
      ) : null}

      <div className="mt-auto flex flex-col gap-2">
        {retryAssist ? (
          <Button variant="outline" onClick={retryAssist}>
            Retry Agent Assist action
          </Button>
        ) : null}
        <Button variant="outline" disabled={entry.actionPending} onClick={() => void entry.resetCall()}>
          <RotateCcw aria-hidden="true" />
          Reset conversation
        </Button>
        <Button variant="destructive" disabled={entry.actionPending} onClick={() => void entry.endCall()}>
          <PhoneOff aria-hidden="true" />
          End conversation
        </Button>
      </div>
    </section>
  );
}

function ActivePairedCall({
  role,
  entry,
  client,
  kitClientFactory,
}: {
  role: RoomRole;
  entry: RoomEntryController;
  client: RoomAccessClient;
  kitClientFactory?: KitClientFactory | undefined;
}) {
  const call = entry.call!;
  const { renderer, onRendererChange } = useAssistView();
  const authority = entry.authority!;
  const conversation = usePairedConversation({
    role,
    call,
    authority,
    roomClient: client,
    kitClientFactory,
  });
  const isVoice = call.modality === "voice";
  const voice = useVoiceCall({
    call,
    controllerId: authority.controllerId,
    controllerEpoch: authority.epoch,
    latestSequence: conversation.chrome.latestSequence,
    replayReady: conversation.replayReady,
    role,
  });
  const notice = conversation.notice?.message ?? entry.notice?.message ?? voice.state.errorMessage ?? null;

  if (role === "agent" && conversation.kitClient !== null) {
    return (
      <div className="h-dvh">
        <CockpitGrid
        assistPanelKey={renderer}
          chrome={conversation.chrome}
          provisionalTranscripts={voice.state.provisionalTranscripts}
          assist={conversation.assist}
          client={conversation.kitClient}
          actions={{
            ...conversation.actions,
            onEnd: () => void entry.endCall(),
            onReset: () => void entry.resetCall(),
          }}
          composerPolicy={{ caller: "hidden", agent: isVoice ? "hidden" : "interactive" }}
          assistPanel={<div className="flex h-full min-h-0 flex-col">
            <div className="min-h-0 flex-1"><LiveAssistPanel renderer={renderer}
              callId={call.callId} canInteract={conversation.replayReady}
              authority={{ controllerId: authority.controllerId, epoch: authority.epoch, scheme: "paired" }}
              assist={conversation.assist}
              onAsk={conversation.actions.onAsk}
              feedActions={conversation.actions}
              onGenerateSummary={conversation.actions.onGenerateSummary}
            /></div>
          </div>}
          translationCapable={conversation.translationCapable}
          translationActive={conversation.translationActive}
          customerLanguage={conversation.customerLanguage}
          onToggleTranslation={conversation.toggleTranslation}
          controls={
            <CallControls
              entry={entry}
              retryAssist={conversation.retryAssist}
              isVoice={isVoice}
              voiceState={voice.state}
              onToggleMute={voice.toggleMute}
              onReconnectAudio={voice.reconnectAudio}
              onEnableAudio={voice.enableAudio}
            />
          }
          header={
            <header className="flex items-center gap-3 border-b bg-card px-4 py-2">
              <h1 className="text-sm font-semibold">Agent Assist Demo Console</h1><ConsoleThemeSelector /><AssistViewSelector renderer={renderer} onChange={onRendererChange} /><ServingRevisionLabel />
              <StatusChip>{call.state}</StatusChip>
              {isVoice ? (
                <span className="flex items-center gap-1 text-xs text-muted-foreground">
                  <Mic className="size-3.5 text-primary" />
                  Voice
                </span>
              ) : null}
              {notice ? (
                <p role="alert" className="ml-auto text-xs text-muted-foreground">
                  {notice}
                </p>
              ) : null}
            </header>
          }
          footer={
            <LiveFooter
              sequence={conversation.chrome.latestSequence}
              isVoice={isVoice}
              voiceState={voice.state}
            />
          }
          className="h-full"
        />
        <CueServiceWatermark callId={call.callId} />
      </div>
    );
  }

  return (
    <section
      className="grid h-dvh grid-rows-[auto_minmax(0,1fr)_auto] bg-muted p-3"
      aria-label="Caller conversation"
    >
      <header className={cn(panelClass, "mb-3 flex items-center gap-3 px-4 py-2 shadow-none")}>
        <Headphones className="size-5 text-primary" aria-hidden="true" />
        <h1 className="text-sm font-semibold">Caller conversation</h1>
        <StatusChip>{call.state}</StatusChip>
        {isVoice ? (
          <span className="ml-auto flex items-center gap-1.5 text-xs text-primary">
            <Mic className="size-4" aria-hidden="true" />
            Voice {voice.state.localConnection}
          </span>
        ) : (
          <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
            <MessageSquare className="size-4" aria-hidden="true" />
            Web chat
          </span>
        )}
      </header>
      <div className="mx-auto grid min-h-0 w-full max-w-4xl grid-cols-[minmax(0,1fr)_15rem] gap-3">
        <section className={panelClass}>
          <TranscriptPanel
            chrome={conversation.chrome}
            provisionalTranscripts={voice.state.provisionalTranscripts}
            translations={conversation.assist.translations}
            onSendTurn={conversation.actions.onSendTurn}
            composerPolicy={{ caller: isVoice ? "hidden" : "interactive", agent: "hidden" }}
            translationActive={conversation.translationActive}
            customerLanguage={conversation.customerLanguage}
          />
        </section>
        <aside className={cn(panelClass, "flex flex-col gap-3 p-3")}>
          <p className="text-overline font-medium uppercase tracking-wide text-muted-foreground">
            Call controls
          </p>
          {isVoice ? (
            <div className="flex flex-col gap-2 rounded-lg border bg-muted/50 p-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Mic</span>
                <span className="font-medium capitalize">
                  {voice.state.muted ? "Muted" : voice.state.localConnection}
                </span>
              </div>
              <Button
                size="sm"
                variant={voice.state.muted ? "secondary" : "outline"}
                onClick={voice.toggleMute}
              >
                {voice.state.muted ? <MicOff className="size-3.5" /> : <Mic className="size-3.5" />}
                {voice.state.muted ? "Unmute mic" : "Mute mic"}
              </Button>
            </div>
          ) : null}
          {notice ? (
            <p role="alert" className="rounded-lg border bg-muted p-3 text-sm leading-6">
              {notice}
            </p>
          ) : null}
          {conversation.retryMessage ? (
            <Button variant="outline" onClick={conversation.retryMessage}>
              Retry message
            </Button>
          ) : null}
          <Button variant="outline" disabled={entry.actionPending} onClick={() => void entry.resetCall()}>
            <RotateCcw aria-hidden="true" />
            Reset conversation
          </Button>
          <Button variant="destructive" disabled={entry.actionPending} onClick={() => void entry.endCall()}>
            <PhoneOff aria-hidden="true" />
            End conversation
          </Button>
        </aside>
      </div>
      <LiveFooter
        sequence={conversation.chrome.latestSequence}
        isVoice={isVoice}
        voiceState={voice.state}
      />
    </section>
  );
}

export function PairedCallExperience({
  role,
  entry,
  client,
  kitClientFactory,
}: {
  role: RoomRole;
  entry: RoomEntryController;
  client: RoomAccessClient;
  kitClientFactory?: KitClientFactory | undefined;
}) {
  const call = entry.call;
  const active = call?.state === "active"
    || call?.state === "reconnecting"
    || (call?.modality === "voice" && call.state === "connecting");
  if (active && entry.authority !== null) {
    return (
      <ActivePairedCall
        role={role}
        entry={entry}
        client={client}
        kitClientFactory={kitClientFactory}
      />
    );
  }

  if (call !== null && new Set(["declined", "expired", "failed", "complete"]).has(call.state)) {
    return (
      <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")} aria-label="Call complete">
        <EmptyState
          Icon={PhoneOff}
          title={call.state === "complete" ? "Conversation ended" : `Call ${call.state}`}
          subtitle="The server has finished this call. Refresh the signed room before starting another."
          className="p-0 py-3"
        />
        <Button onClick={() => void entry.retry()}>Return to room</Button>
      </section>
    );
  }

  if (role === "agent" && call !== null) {
    const incomingVoice = call.modality === "voice";
    return (
      <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")} aria-label="Incoming call">
        <PanelHeader
          overline="Signed room"
          title={`Incoming ${call.modality} call`}
          right={<StatusChip>{call.state}</StatusChip>}
        />
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {incomingVoice ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-primary/30 bg-secondary/30 px-2.5 py-0.5 font-medium text-primary">
              <Mic className="size-3.5" aria-hidden="true" />
              Web voice · Live 2-browser audio
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full border bg-muted px-2.5 py-0.5 font-medium text-foreground">
              <MessageSquare className="size-3.5" aria-hidden="true" />
              Web chat · Live text transcript
            </span>
          )}
        </div>
        <p className="text-sm leading-6 text-muted-foreground">
          A Caller is waiting. Accept to connect the Agent Desktop, CRM screen pop, and live Agent Assist stream.
        </p>
        <div className="flex gap-2">
          <Button disabled={entry.actionPending} onClick={() => void entry.acceptCall()}>
            Accept call
          </Button>
          <Button
            disabled={entry.actionPending || call.state !== "offering"}
            variant="outline"
            onClick={() => void entry.declineCall()}
          >
            Decline call
          </Button>
        </div>
      </section>
    );
  }

  if (role === "caller" && call !== null) {
    return (
      <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")} aria-label="Call offer">
        <EmptyState
          Icon={MessageSquare}
          title="Waiting for the Agent to accept"
          subtitle={`Your ${call.modality} offer is live. Keep this tab open while the Agent responds.`}
          className="p-0 py-3"
        />
        <div className="flex items-center justify-center gap-2 text-xs text-muted-foreground">
          {call.modality === "voice" ? (
            <span className="flex items-center gap-1 text-primary">
              <Mic className="size-4" aria-hidden="true" />
              Voice ready
            </span>
          ) : (
            <span className="flex items-center gap-1">
              <MessageSquare className="size-4" aria-hidden="true" />
              Web chat ready
            </span>
          )}
        </div>
      </section>
    );
  }

  return null;
}
