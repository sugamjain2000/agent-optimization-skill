// The human transcript on the stock assistant-ui thread, with the
// dual-speaker composer in the Composer slot and the tinted panel header
// (overline + lifecycle chip — mockup review 2026-08-28). The thread
// viewport is this panel's single scroll container.
import { AssistantRuntimeProvider } from "@assistant-ui/react";
import type { CompanionClientState } from "@gecx/companion-kit/replay";
import { Ellipsis, Languages } from "lucide-react";
import { createContext, useCallback, useContext, type ReactNode } from "react";

import { Thread } from "@/baseline/components/assistant-ui/thread";
import { Button } from "@/baseline/components/ui/button";

import type { ChromeView, ProvisionalTranscriptTurn } from "../../state/conversationState";
import { EmptyState, PanelHeader, StatusChip } from "../chrome/primitives";
import { HumanThread } from "./HumanThread";
import {
  TurnComposers,
  languageDisplayName,
  languageShortCode,
  type ComposerPolicy,
  type SendTurn,
} from "./TurnComposers";
import { TurnTail } from "./TurnTail";
import { useTranscriptRuntime } from "./useTranscriptRuntime";

// The transcript's own empty state — the assistant greeting belongs to
// the reactive chat, never to the human conversation.
function TranscriptWelcome() {
  // flex-1 centers the empty state in the space above the docked
  // composer (thread emptyLayout="docked").
  return (
    <EmptyState
      Icon={Ellipsis}
      title="No messages yet"
      subtitle="Turns appear here once the conversation starts."
      className="flex-1"
    />
  );
}

interface ComposerSlot {
  composer?: ReactNode | undefined;
  onSendTurn?: SendTurn | undefined;
  composerPolicy?: ComposerPolicy | undefined;
  translationActive?: boolean | undefined;
  customerLanguage?: string | undefined;
  sample: boolean;
}
const ComposerContext = createContext<ComposerSlot>({ sample: false });

/** The component type stays stable while its injected content changes. */
function TranscriptComposer({ autoFocus }: { autoFocus?: boolean | undefined }) {
  const {
    composer,
    onSendTurn,
    composerPolicy,
    translationActive,
    customerLanguage,
    sample,
  } = useContext(ComposerContext);
  return (
    composer ?? (
      <TurnComposers
        onSendTurn={onSendTurn}
        autoFocus={autoFocus}
        policy={composerPolicy}
        translationActive={translationActive}
        customerLanguage={customerLanguage}
        readOnlyPlaceholder={sample ? "Type a message…" : undefined}
      />
    )
  );
}

export function TranscriptPanel({
  chrome,
  provisionalTranscripts,
  translations,
  translationCapable,
  translationActive,
  customerLanguage,
  onToggleTranslation,
  onSendTurn,
  composerPolicy,
  composer,
  sample = false,
  scrollManaged = false,
  showSpeakerBadges = true,
}: {
  chrome: ChromeView;
  provisionalTranscripts?: readonly ProvisionalTranscriptTurn[] | undefined;
  translations?: CompanionClientState["translations"] | undefined;
  /** Whether the workspace/profile is capable of live translation. */
  translationCapable?: boolean | undefined;
  /** Live-translation active for this conversation (host-known). */
  translationActive?: boolean | undefined;
  customerLanguage?: string | undefined;
  onToggleTranslation?: ((enabled: boolean) => void) | undefined;
  onSendTurn?: SendTurn | undefined;
  composerPolicy?: ComposerPolicy | undefined;
  composer?: ReactNode | undefined;
  sample?: boolean | undefined;
  scrollManaged?: boolean | undefined;
  showSpeakerBadges?: boolean | undefined;
}) {
  const runtime = useTranscriptRuntime(
    chrome,
    translations,
    translationActive,
    provisionalTranscripts,
  );
  const MessageTail = useCallback(
    () => <TurnTail showSpeakerBadges={showSpeakerBadges} />,
    [showSpeakerBadges],
  );

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ComposerContext.Provider
        value={{
          composer,
          onSendTurn,
          composerPolicy,
          translationActive,
          customerLanguage,
          sample,
        }}
      >
        <div
          className="grid h-full grid-rows-[auto_minmax(0,1fr)]"
          data-show-speaker-badges={showSpeakerBadges ? "true" : "false"}
        >
          <PanelHeader
            overline="Human conversation"
            title="Conversation"
            right={
              <div className="flex items-center gap-2">
                {translationCapable ? (
                  <Button
                    type="button"
                    size="xs"
                    variant={translationActive ? "secondary" : "outline"}
                    aria-pressed={Boolean(translationActive)}
                    aria-label={
                      languageShortCode(customerLanguage) === "ES"
                        ? "Toggle live Spanish-English translation"
                        : `Toggle live ${languageDisplayName(customerLanguage)}-English translation`
                    }
                    data-testid="transcript-translation-toggle"
                    disabled={!onToggleTranslation}
                    onClick={() => onToggleTranslation?.(!translationActive)}
                  >
                    <Languages className="size-3.5" aria-hidden="true" />
                    <span>
                      {`${languageShortCode(customerLanguage)} ↔ EN · ${translationActive ? "On" : "Off"}`}
                    </span>
                  </Button>
                ) : null}
                <StatusChip>{chrome.modality === "voice" ? "Voice" : "Text"}</StatusChip>
              </div>
            }
          />
          <HumanThread className="h-full min-h-0 [&_.aui-thread-root]:h-full">
            {/* MessageTail renders the per-turn time plus live-translation
                lines on turns whose metadata carries one. */}
            <Thread
              autoFocus={false}
              emptyLayout="docked"
              components={{
                Composer: TranscriptComposer,
                Welcome: TranscriptWelcome,
                MessageTail,
                readOnly: sample,
                messageActions: "copy",
                dockComposer: true,
                scrollManaged,
              }}
            />
          </HumanThread>
        </div>
      </ComposerContext.Provider>
    </AssistantRuntimeProvider>
  );
}
