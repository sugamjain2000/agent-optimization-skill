import { Headphones, Info, MicOff, User } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useCallback, useState } from "react";

import { Input } from "@/baseline/components/ui/input";
import { cn } from "@/baseline/lib/utils";

import {
  useCallerTurnQueue,
  type CallerTurnAuthority,
  type CallerTurnItem,
} from "../../media/callerTurnPlayback";
import type { MediaRole } from "../../media/protocol";
import type {
  PresenterSpeakGesture,
  PresenterVoiceViewState,
} from "../../media/usePresenterVoiceCall";
import { useSpaceToMute } from "../../media/useSpaceToMute";
import { tid } from "../../cockpit/testids";

interface Position {
  route: MediaRole | null;
  label: string;
  Icon: LucideIcon;
  title: string;
}

// One microphone, three latched positions — the voice equivalent of the two
// text composers plus a center that routes nowhere (mute all).
const POSITIONS: Position[] = [
  { route: "caller", label: "Caller", Icon: User, title: "Route your mic to the caller leg" },
  { route: null, label: "Muted", Icon: MicOff, title: "Mute all — route your mic nowhere" },
  { route: "agent", label: "Agent", Icon: Headphones, title: "Route your mic to the agent leg" },
];

interface PresenterVoiceComposerProps {
  beginSpeak(role: MediaRole, gesture?: PresenterSpeakGesture): boolean;
  endSpeak(role?: MediaRole, gesture?: PresenterSpeakGesture): void;
  ready: boolean;
  state: PresenterVoiceViewState;
  callId?: string | null | undefined;
  authority?: CallerTurnAuthority | null | undefined;
  callerTurns?: ReadonlyArray<string | CallerTurnItem> | undefined;
  customerLanguage?: string | undefined;
  callerTtsVoice?: string | undefined;
}

/** Latched mic routing for the single-player presenter: the selection is the
 * routed leg — requestedRole while the route-ack is in flight, speakingRole
 * once live — and `null` is the center "Muted" position. The leg stays open
 * until the operator slides away (blur or tab-hide still releases it). */
export function PresenterVoiceComposer({
  beginSpeak,
  endSpeak,
  ready,
  state,
  callId,
  authority,
  callerTurns,
  customerLanguage,
  callerTtsVoice,
}: PresenterVoiceComposerProps) {
  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [customLine, setCustomLine] = useState("");
  const infoOpen = hovered || pinned;

  const routed = state.speakingRole ?? state.requestedRole;
  const select = useCallback(
    (route: MediaRole | null) => {
      if (!ready || route === routed || (route === "agent" && state.muted)) return;
      if (routed !== null) endSpeak(routed);
      if (route !== null) beginSpeak(route);
    },
    [beginSpeak, endSpeak, ready, routed, state.muted],
  );

  useSpaceToMute({
    enabled: ready,
    route: routed,
    select,
  });

  const queue = useCallerTurnQueue({
    sessionId: callId,
    authority,
    rawCallerTurns: callerTurns,
    customerLanguage: customerLanguage ?? "en-US",
    callerTtsVoice,
    onBeforeSpeak: () => {
      if (routed !== null) {
        endSpeak(routed);
      }
    },
    onAutoAdvanceAgent: () => {
      if (ready && !state.muted) {
        beginSpeak("agent");
      }
    },
  });

  const showCallerTurnBar = Boolean(callId && authority);
  const currentTurn = queue.callerTurns[queue.currentCallerTurnIndex];
  const canPlayScripted = ready && !queue.callerTurnSpeaking && Boolean(currentTurn);
  const canPlayCustom = ready && !queue.callerTurnSpeaking && customLine.trim().length > 0;

  return (
    <div className="flex flex-col gap-2" aria-label="Presenter voice controls">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <div
          role="radiogroup"
          aria-label="Microphone routing"
          data-testid={tid.voiceMicRoute}
          className="inline-flex rounded-full bg-muted p-0.5"
        >
          {POSITIONS.map(({ route, label, Icon, title }) => {
            const selected = routed === route;
            const live = route !== null && state.speakingRole === route;
            const disabled = !ready || (route === "agent" && state.muted) || queue.callerTurnSpeaking;
            return (
              <button
                key={label}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={disabled}
                data-route={route ?? "muted"}
                title={route === "agent" && state.muted ? "Agent mic is muted" : title}
                onClick={() => select(route)}
                className={cn(
                  "relative flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs",
                  selected
                    ? "bg-card font-medium text-primary shadow-(--elevation-raised)"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon className="size-3.5" aria-hidden="true" />
                {label}
                {live ? <span className="size-1.5 rounded-full bg-destructive" aria-hidden="true" /> : null}
              </button>
            );
          })}
        </div>

        <div
          className="relative inline-flex items-center"
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
        >
          <button
            type="button"
            data-testid="dual-mic-shortcuts-info"
            aria-label="Microphone keyboard shortcuts"
            aria-expanded={infoOpen}
            title="Keyboard shortcuts: ← Caller · → Agent · Space Mute/Unmute (tap) or Push-to-Talk (hold)"
            onClick={() => setPinned((prev) => !prev)}
            onBlur={() => setPinned(false)}
            className="inline-flex size-6 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <Info className="size-3.5" aria-hidden="true" />
          </button>
          {infoOpen ? (
            <div
              role="tooltip"
              data-testid="dual-mic-shortcuts-popover"
              className="absolute bottom-full left-1/2 z-40 mb-1.5 w-64 -translate-x-1/2 rounded-lg border bg-card p-2.5 text-xs text-foreground shadow-(--elevation-overlay)"
            >
              <p className="font-semibold text-foreground">2-Mic Keyboard Shortcuts</p>
              <p className="mt-0.5 text-overline text-muted-foreground">
                Click Caller or Agent once to activate:
              </p>
              <ul className="mt-1.5 space-y-1 text-overline text-muted-foreground">
                <li className="flex items-center justify-between gap-2">
                  <span>Switch to Caller</span>
                  <kbd className="rounded border bg-muted px-1.5 py-0.5 font-medium text-foreground">←</kbd>
                </li>
                <li className="flex items-center justify-between gap-2">
                  <span>Switch to Agent</span>
                  <kbd className="rounded border bg-muted px-1.5 py-0.5 font-medium text-foreground">→</kbd>
                </li>
                <li className="flex items-center justify-between gap-2">
                  <span>Mute / Unmute active role</span>
                  <kbd className="rounded border bg-muted px-1.5 py-0.5 font-medium text-foreground">Space (tap)</kbd>
                </li>
                <li className="flex items-center justify-between gap-2">
                  <span>Push-to-Talk while muted</span>
                  <kbd className="rounded border bg-muted px-1.5 py-0.5 font-medium text-foreground">Space (hold)</kbd>
                </li>
              </ul>
            </div>
          ) : null}
        </div>
      </div>

      {showCallerTurnBar ? (
        <div
          data-testid="duplex-caller-turn-bar"
          className="flex flex-wrap items-center gap-2 rounded-lg border bg-card px-3 py-1.5 text-xs"
        >
          {queue.callerTurns.length > 0 && currentTurn ? (
            <>
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  data-testid="prev-caller-turn-btn"
                  aria-label="Previous caller turn"
                  disabled={queue.currentCallerTurnIndex <= 0 || queue.callerTurnSpeaking}
                  onClick={() => queue.selectCallerTurn(queue.currentCallerTurnIndex - 1)}
                  className="rounded border bg-muted px-2 py-0.5 font-medium text-foreground disabled:opacity-40"
                >
                  &lt;
                </button>
                <span
                  data-testid="caller-turn-badge"
                  className="rounded bg-muted px-2 py-0.5 font-medium text-muted-foreground"
                >
                  Turn {queue.currentCallerTurnIndex + 1} of {queue.callerTurns.length}
                </span>
                <button
                  type="button"
                  data-testid="next-caller-turn-btn"
                  aria-label="Next caller turn"
                  disabled={queue.currentCallerTurnIndex >= queue.callerTurns.length - 1 || queue.callerTurnSpeaking}
                  onClick={() => queue.selectCallerTurn(queue.currentCallerTurnIndex + 1)}
                  className="rounded border bg-muted px-2 py-0.5 font-medium text-foreground disabled:opacity-40"
                >
                  &gt;
                </button>
              </div>
              <span
                data-testid="caller-turn-preview"
                className="min-w-0 flex-1 truncate text-foreground"
                title={currentTurn.text}
              >
                {currentTurn.text}
              </span>
              <button
                type="button"
                data-testid="play-caller-turn-btn"
                disabled={!canPlayScripted}
                onClick={() => {
                  void queue.playCallerTurn();
                }}
                className="rounded-full bg-primary px-3 py-1 font-medium text-primary-foreground disabled:opacity-50"
              >
                {queue.callerTurnSpeaking ? "Caller Speaking..." : "Play Caller Turn"}
              </button>
            </>
          ) : (
            <>
              <Input
                type="text"
                appearance="embedded"
                aria-label="Caller TTS line"
                placeholder="Synthesize a caller turn…"
                value={customLine}
                onChange={(event) => setCustomLine(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && canPlayCustom) {
                    event.preventDefault();
                    const text = customLine.trim();
                    setCustomLine("");
                    void queue.speakCallerTurn(text);
                  }
                }}
                className="h-7 min-w-0 flex-1 rounded-md border bg-muted/40 px-2.5 py-1 text-xs"
              />
              <button
                type="button"
                data-testid="play-caller-turn-btn"
                disabled={!canPlayCustom}
                onClick={() => {
                  const text = customLine.trim();
                  if (!text) return;
                  setCustomLine("");
                  void queue.speakCallerTurn(text);
                }}
                className="rounded-full bg-primary px-3 py-1 font-medium text-primary-foreground disabled:opacity-50"
              >
                {queue.callerTurnSpeaking ? "Caller Speaking..." : "Play Caller Turn"}
              </button>
            </>
          )}
          {queue.callerTurnError ? (
            <p role="status" className="w-full text-xs text-destructive">
              {queue.callerTurnError}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground" aria-live="polite">
        <span>Caller {state.legs.caller.replace(/_/g, " ")}</span>
        <span>Agent {state.legs.agent.replace(/_/g, " ")}</span>
      </div>
    </div>
  );
}
