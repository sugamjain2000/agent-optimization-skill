// Live compatibility wrapper around the presentation-only cockpit.
import { CompanionProvider, type HeadlessCompanionClient } from "@gecx/companion-kit";
import { useMemo } from "react";
import { useDemo } from "@/api/useDemo";
import { CockpitView, type CockpitViewProps } from "./CockpitView";
import type { FeedActions } from "./assist/proactive/ProactiveFeed";
import { ControlsPanel } from "./controls/ControlsPanel";
import type { HandoffWhisperData } from "./crm/CrmPanelView";
import { TurnComposers, type ComposerDraft, type SendTurn } from "./transcript/TurnComposers";

export interface CockpitActions extends FeedActions {
  onStart?: (() => void) | undefined;
  onEnd?: (() => void) | undefined;
  onReset?: (() => void) | undefined;
  onSendTurn?: SendTurn | undefined;
  replyDraft?: ComposerDraft | undefined;
  onAsk?: ((question: string) => void) | undefined;
  onGenerateSummary?: (() => void | Promise<void>) | undefined;
}

interface CockpitGridProps extends Omit<CockpitViewProps, "customer" | "customerVisible" | "onSendTurn"> {
  client: HeadlessCompanionClient;
  customer?: CockpitViewProps["customer"] | undefined;
  actions?: CockpitActions | undefined;
}

function readUrlHandoff(): HandoffWhisperData | null {
  if (typeof window === "undefined") return null;
  try {
    const params = new URLSearchParams(window.location.search);
    const reason = params.get("handoffReason") ?? params.get("handoff_reason");
    const summary = params.get("handoffSummary") ?? params.get("handoff_summary");
    if (!reason && !summary) return null;
    const customerName = params.get("handoffCustomer") ?? params.get("handoff_customer");
    const verifiedRaw = params.get("handoffVerified") ?? params.get("handoff_verified");
    const verified =
      verifiedRaw === "1" || verifiedRaw === "true"
        ? true
        : verifiedRaw === "0" || verifiedRaw === "false"
          ? false
          : undefined;
    return {
      source: "live",
      reason,
      summary,
      customerName,
      verified,
    };
  } catch {
    return null;
  }
}

export function CockpitGrid({ client, customer, actions = {}, controls, footer, handoff, ...view }: CockpitGridProps) {
  const { package: loadedPackage } = useDemo();
  const resolvedHandoff = useMemo(() => handoff !== undefined ? handoff : readUrlHandoff(), [handoff]);

  return <CompanionProvider client={client} autoConnect={false}>
    <CockpitView
      {...view}
      customer={customer ?? loadedPackage?.customerCard ?? { fields: [], activity: [] }}
      customerVisible={view.chrome.stage != null && view.chrome.stage !== "starting"}
      handoff={resolvedHandoff}
      onSendTurn={actions.onSendTurn}
      transcriptComposer={view.transcriptComposer ?? (
        <TurnComposers
          key={view.assist.conversationId}
          onSendTurn={actions.onSendTurn}
          policy={view.composerPolicy}
          stagedReply={actions.replyDraft}
          translationActive={view.translationActive}
          customerLanguage={view.customerLanguage}
        />
      )}
      controls={controls ?? <ControlsPanel chrome={view.chrome} onStart={actions.onStart} onEnd={actions.onEnd} onReset={actions.onReset} />}
      footer={footer}
    />
  </CompanionProvider>;
}
