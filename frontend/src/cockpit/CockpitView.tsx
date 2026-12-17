// The three-panel cockpit. Structural rules from the cockpit UI spec:
// the header is a row of this grid (no viewport-height calculations),
// every panel owns exactly one scroll container, and no CSS targets bare
// elements by position. State arrives as two folds over one stream: the
// kit's assist state and the host's chrome view.
import type { ReactNode } from "react";
import { AssistErrorBoundary } from "./assist/AssistErrorBoundary";

import { cn } from "@/baseline/lib/utils";

import { tid } from "./testids";
import type { CompanionClientState } from "../state/companionState";
import type { ChromeView, ProvisionalTranscriptTurn } from "../state/conversationState";
import { panelClass } from "./chrome/primitives";
import {
  CrmPanelView,
  HandoffWhisperBanner,
  ScreenPopView,
  hasCrmContent,
  type CustomerContext,
  type HandoffWhisperData,
} from "./crm/CrmPanelView";
import { DemoFocus, DemoFocusContext, type DemoFocusTarget } from "@/demo-mode/DemoFocus";
import type { ComposerPolicy, SendTurn } from "./transcript/TurnComposers";
import { TranscriptPanel } from "./transcript/TranscriptPanel";

export interface CockpitViewProps {
  chrome: ChromeView;
  provisionalTranscripts?: readonly ProvisionalTranscriptTurn[] | undefined;
  assist: CompanionClientState;
  customer: CustomerContext;
  customerVisible: boolean;
  handoff?: HandoffWhisperData | null | undefined;
  assistPanel: ReactNode;
  assistPanelKey?: string | undefined;
  header?: ReactNode | undefined;
  controls?: ReactNode | undefined;
  /** Host-owned screen pop; shared recordings retain the default CRM view. */
  customerPanel?: ReactNode | undefined;
  footer?: ReactNode | undefined;
  transcriptComposer?: ReactNode | undefined;
  contextPanel?: ReactNode | undefined;
  demoTarget?: DemoFocusTarget | undefined;
  presentationFocus?: DemoFocusTarget["surface"] | undefined;
  composerPolicy?: ComposerPolicy | undefined;
  translationCapable?: boolean | undefined;
  translationActive?: boolean | undefined;
  customerLanguage?: string | undefined;
  onToggleTranslation?: ((enabled: boolean) => void) | undefined;
  showSpeakerBadges?: boolean | undefined;
  className?: string | undefined;
  readOnly?: boolean | undefined;
  transcriptScrollManaged?: boolean | undefined;
  onSendTurn?: SendTurn | undefined;
}

/** Presentation only: no live client, package lookup, or session lifecycle. */
export function CockpitView({
  chrome,
  provisionalTranscripts,
  assist,
  customer,
  customerVisible,
  handoff,
  assistPanel,
  assistPanelKey,
  header,
  controls,
  customerPanel,
  footer,
  transcriptComposer,
  contextPanel,
  demoTarget,
  presentationFocus,
  composerPolicy,
  translationCapable,
  translationActive,
  customerLanguage,
  onToggleTranslation,
  showSpeakerBadges,
  className,
  readOnly = false,
  transcriptScrollManaged = false,
  onSendTurn,
}: CockpitViewProps) {
  // Panels are cards on a canvas (mockup review 2026-08-28; layout nits
  // 2026-08-28): the title is a real chrome bar, the page ground is the
  // muted canvas token, and the columns split 20/40/40 — the left column
  // fits the profile and controls to content around a flexible CRM region; the
  // right column stacks the assist feed over the companion workspace,
  // with the resize handle living in the canvas gap. The lifecycle
  // stage reads from the transcript panel's status chip.
  const panel = panelClass;

  return (
    <DemoFocusContext.Provider value={demoTarget ?? null}>
    <div
      data-testid={tid.cockpit}
      className={cn(
        "grid grid-rows-[auto_minmax(0,1fr)_auto] bg-muted text-foreground",
        className,
      )}
    >
      {header ?? <header data-testid={tid.cockpitHeader} className="flex items-center gap-3 border-b bg-card px-4 py-2">
        <h1 className="text-sm font-semibold">Agent Assist Demo Console</h1>
      </header>}
      <div className="grid min-h-0 min-w-0 grid-cols-[minmax(0,1fr)_minmax(0,2fr)_minmax(0,2fr)] gap-2 p-2">
        <div className="flex min-h-0 min-w-0 flex-col gap-2">
          {customerVisible && handoff ? <HandoffWhisperBanner handoff={handoff} /> : null}
          {customerPanel ? <aside data-testid={tid.customerPanel} className={cn(panel, "overflow-y-auto")}>{customerPanel}</aside> : <>
            <aside data-testid={tid.customerPanel} className={cn(panel, "shrink-0")}><ScreenPopView active={customerVisible} customer={customer} /></aside>
            {customerVisible && hasCrmContent(customer) ? <aside className={cn(panel, "flex-1")}>
              <CrmPanelView active customer={customer} profileSeparated />
            </aside> : null}
          </>}
          <aside data-testid={tid.callControls} className={cn(panel, "relative z-20 mt-auto flex min-h-0 flex-col overflow-visible")}>
            {controls}
          </aside>
        </div>
        <section data-testid={tid.transcript} data-demo-current={presentationFocus === "transcript" ? "transcript" : undefined} className={cn(panel, "flex min-w-0 flex-col", presentationFocus === "transcript" && "ring-2 ring-primary")}>
          {contextPanel}
          <div className="min-h-0 flex-1">
          <DemoFocus surface="transcript" fill>
          <TranscriptPanel
            chrome={chrome}
            provisionalTranscripts={provisionalTranscripts}
            translations={assist.translations}
            translationCapable={translationCapable}
            translationActive={translationActive}
            customerLanguage={customerLanguage}
            onToggleTranslation={onToggleTranslation}
            showSpeakerBadges={showSpeakerBadges}
            onSendTurn={onSendTurn}
            composerPolicy={composerPolicy}
            composer={transcriptComposer}
            sample={readOnly}
            scrollManaged={transcriptScrollManaged}
          />
          </DemoFocus>
          </div>
        </section>
        <aside data-testid={tid.assistPanel} className="min-h-0 min-w-0"><AssistErrorBoundary key={`${assist.conversationId}:${assistPanelKey ?? ""}`}>{assistPanel}</AssistErrorBoundary></aside>
      </div>
      {/* Bottom chrome bar: mirrors the title bar so the bento frame
          closes top and bottom (nit review 2026-08-28). Facts only. */}
      {footer}
    </div>
    </DemoFocusContext.Provider>
  );
}
