import { type ReactNode } from "react";
import { CockpitView, type CockpitViewProps } from "../../cockpit/CockpitView";
import { ReplayAssistPanel } from "../../cockpit/assist/ReplayAssistPanel";
import type { RecordedWelcome } from "../../cockpit/assist/reactive/RecordedReactiveChat";
import type { GuidedDemoScript } from "../../demo-mode/recordingScript";
import { GuidedDemoControls } from "./GuidedDemoControls";
import { useGuidedDemo, type GuidedDemoPlayback } from "./useGuidedDemo";
import { ReplayCallControls } from "../../cockpit/controls/ReplayCallControls";

export interface RecordingPlayerViewProps extends Omit<CockpitViewProps, "assist" | "chrome" | "assistPanel" | "demoTarget" | "onSendTurn" | "readOnly"> {
  playback: GuidedDemoPlayback;
  welcome?: RecordedWelcome | undefined;
  navigationExtra?: ReactNode | undefined;
  hideNavigation?: boolean | undefined;
  navigationMode?: "guided" | "replay" | undefined;
}

/** Shared presentation for hosts that retain the hook above other modes.
 * Replay assistance renders the React workspace; the Google module only
 * attaches to live provider conversations. */
export function RecordingPlayerView({ playback, welcome, navigationExtra, hideNavigation = false, navigationMode = "guided", className, ...view }: RecordingPlayerViewProps) {
  const inCallPanel = navigationMode === "replay" && !view.controls && !hideNavigation;
  const navigation = !hideNavigation ? <GuidedDemoControls mode={navigationMode} inCallPanel={inCallPanel} index={playback.index} initialPosition={playback.initialPosition} total={playback.total}
      title={playback.checkpoint?.title ?? (playback.index === -1 ? "Conversation context" : "Demo unavailable")}
      error={playback.error} onBack={playback.back} onAdvance={playback.advance} onRestart={playback.restart}
      extra={navigationExtra} /> : null;
  return <div className={className ?? "flex min-h-0 flex-1 flex-col"}>
    {!inCallPanel ? navigation : null}
    <CockpitView {...view} chrome={playback.chrome} assist={playback.assist}
      controls={view.controls ?? <ReplayCallControls events={playback.events}>{inCallPanel ? navigation : null}</ReplayCallControls>}
      demoTarget={playback.error ? undefined : playback.checkpoint?.target} readOnly
      composerPolicy={view.composerPolicy ?? { caller: "readonly", agent: "readonly" }}
      className="min-h-0 flex-1"
      assistPanel={<ReplayAssistPanel assist={playback.assist} welcome={welcome} approvableExecutionIds={playback.approvableExecutionIds} onApprove={playback.approvableExecutionIds.length ? playback.approve : undefined} />}
    />
  </div>;
}

export interface RecordingPlayerProps extends Omit<RecordingPlayerViewProps, "playback"> {
  script: GuidedDemoScript;
  initialPosition?: -1 | 0 | undefined;
}

/** A complete injected recording player with no package or live-session fetch. */
export function RecordingPlayer({ script, initialPosition = 0, ...view }: RecordingPlayerProps) {
  const playback = useGuidedDemo(script, initialPosition);
  return <RecordingPlayerView {...view} playback={playback} />;
}
