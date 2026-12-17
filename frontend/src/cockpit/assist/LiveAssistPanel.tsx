import { lazy, Suspense } from "react";
import type { CompanionClientState } from "../../state/companionState";
import { AssistPanel } from "./AssistPanel";
import type { FeedActions } from "./proactive/ProactiveFeed";
import { AssistStatusNotice } from "./uim/AssistStatusNotice";
import { useNotifierTokenState, type NotifierAuthority } from "./uim/useNotifierToken";
import type { AssistRenderer } from "./view-settings";

const UimAssistPanel = lazy(() => import("./uim/UimAssistPanel").then(module => ({ default: module.UimAssistPanel })));

/** Swap only the panel. The owning host retains the client, session and transcript. */
export function LiveAssistPanel({
  renderer,
  assist,
  callId,
  conversationName,
  authority,
  canInteract,
  onAsk,
  feedActions,
  onGenerateSummary,
  callStage,
  replaySummaryId,
  assistantCollapsed,
}: {
  renderer: AssistRenderer;
  assist: CompanionClientState;
  /** Active call identity; the notifier-token request carries it so the
   *  gateway can return that call's provider binding. */
  callId?: string | undefined;
  /** Bound provider conversation resource name when the host already knows
   *  it; otherwise the token response's `conversation` is used. */
  conversationName?: string | undefined;
  /** Controller authority the UIM token route requires — presenter or paired
   *  Agent, matching the session cookie the browser carries. */
  authority?: NotifierAuthority | null | undefined;
  canInteract?: boolean | undefined;
  onAsk?: ((question: string) => void) | undefined;
  feedActions?: FeedActions | undefined;
  onGenerateSummary?: (() => void | Promise<void>) | undefined;
  callStage?: string | undefined;
  replaySummaryId?: string | undefined;
  assistantCollapsed?: boolean | undefined;
}) {
  const notifier = useNotifierTokenState(renderer === "uim", callId ?? null, authority);
  if (renderer === "react") {
    return (
      <AssistPanel
        assist={assist}
        onAsk={onAsk}
        feedActions={feedActions}
        onGenerateSummary={onGenerateSummary}
        callStage={callStage}
      />
    );
  }

  if (notifier.status === "off") return null;
  if (notifier.status === "unconfigured" || (notifier.status === "failed" && !notifier.token)) {
    return (
      <div className="p-3">
        <AssistStatusNotice status={notifier.status} />
      </div>
    );
  }

  // The module renders only what the provider conversation carries — until a
  // call binds there is nothing interactive, so the standby mount stays inert.
  const bound = conversationName ?? notifier.token?.conversation;
  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      <Suspense fallback={<p role="status" className="p-4 text-sm">Loading Google UI modules…</p>}>
        <UimAssistPanel
          conversationName={bound}
          standbyConversationName={notifier.token?.standbyConversation}
          conversationProfileName={notifier.token?.conversationProfile}
          notifierToken={notifier.token?.token}
          interactive={canInteract !== false && Boolean(bound)}
          channel={callStage === "active_text" ? "chat" : "voice"}
          onSuggestedMessageSelected={
            feedActions?.onUseReply ? (message) => feedActions.onUseReply?.(undefined, message) : undefined
          }
          replaySummaryId={replaySummaryId}
          assistantCollapsed={assistantCollapsed}
        />
      </Suspense>
    </div>
  );
}
