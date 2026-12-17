import { Button } from "@/baseline/components/ui/button";
import type { ChromeView } from "../../state/conversationState";
import { AudioTransportChooser, type ConsoleAudioTransport } from "./AudioTransportChooser";
import { CallControlsView, type AudioRecoveryAction } from "./CallControlsView";

export function ControlsPanel({ chrome, onStart, onEnd, startModality, onStartModalityChange, voiceAvailable = false, selectionDisabled = false, voiceControls, audioTransport }: {
  chrome: ChromeView;
  onStart?: (() => void) | undefined;
  onEnd?: (() => void) | undefined;
  /** Retained for host compatibility; Reset belongs in the host toolbar. */
  onReset?: (() => void) | undefined;
  startModality?: "chat" | "voice" | undefined;
  onStartModalityChange?: ((modality: "chat" | "voice") => void) | undefined;
  voiceAvailable?: boolean;
  selectionDisabled?: boolean;
  voiceControls?: {
    muted?: boolean | undefined;
    onToggleMute?: (() => void) | undefined;
    error?: string | null | undefined;
    recovery?: AudioRecoveryAction | undefined;
  } | undefined;
  /** Present only when the surface composes the runtime transport chooser. */
  audioTransport?: {
    value: ConsoleAudioTransport;
    onChange: (transport: ConsoleAudioTransport) => void;
    phoneAvailable: boolean;
    pairedAvailable: boolean;
    pairedSeating: boolean;
  } | undefined;
}) {
  const stage = chrome.stage ?? "idle";
  const active = stage === "active_text" || stage === "active_voice";
  const canStart = stage === "idle" || stage === "ended" || stage === "failed";
  const state = active ? "Connected" : stage === "idle" ? "Ready" : stage.charAt(0).toUpperCase() + stage.slice(1);
  return <CallControlsView
    status={`${state} · ${chrome.modality === "voice" ? "Voice" : "Text"} · ${chrome.duration ?? "—"}`}
    startLabel="Start conversation" onStart={canStart ? onStart : undefined}
    onEnd={active ? onEnd : undefined} endPending={stage === "ending"}
    muted={chrome.modality === "voice"
      // A host that passes voiceControls (the browser-mic presenter) owns the
      // mute row entirely — its mic switch covers it. The ADVOCATE fallback
      // remains for voice calls with no local controls (the phone leg).
      ? voiceControls ? voiceControls.muted : !!chrome.media.ADVOCATE?.muted
      : undefined}
    onToggleMute={voiceControls?.onToggleMute}
    audioRecovery={voiceControls?.recovery}
    error={voiceControls?.error ?? chrome.failureCode}
    options={startModality && onStartModalityChange ? <div className="grid gap-2" aria-label="Conversation modality">
      <div className="grid grid-cols-2 gap-2">
        <Button size="sm" variant={startModality === "chat" ? "secondary" : "outline"} disabled={!canStart || selectionDisabled} aria-pressed={startModality === "chat"} onClick={() => onStartModalityChange("chat")}>Text</Button>
        <Button size="sm" variant={startModality === "voice" ? "secondary" : "outline"} disabled={!canStart || !voiceAvailable || selectionDisabled} aria-pressed={startModality === "voice"} onClick={() => onStartModalityChange("voice")}>Voice</Button>
      </div>
      {startModality === "voice" && audioTransport ? (
        <AudioTransportChooser
          value={audioTransport.value}
          onChange={audioTransport.onChange}
          phoneAvailable={audioTransport.phoneAvailable}
          pairedAvailable={audioTransport.pairedAvailable}
          pairedSeating={audioTransport.pairedSeating}
          disabled={!canStart || selectionDisabled}
        />
      ) : null}
    </div> : null}
  />;
}
