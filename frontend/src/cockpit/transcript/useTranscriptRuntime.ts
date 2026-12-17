// The assistant-ui external-store binding for the human transcript.
// In this agent-facing view, Agent uses the outgoing (user/right) bubble
// and Caller uses the incoming (assistant/left) bubble. These are display
// roles only; canonical authorRole and speaker-explicit sends stay unchanged.
//
// Live translation joins here (GDC-010): kit `state.translations` is keyed by
// messageId (with fallback text-matching when provider IDs diverge); a turn's
// translation rides the thread message's metadata for the MessageTail slot.
import {
  ExportedMessageRepository,
  type AssistantRuntime,
  type ThreadMessage,
  type ThreadMessageLike,
  useExternalStoreRuntime,
} from "@assistant-ui/react";
import type { CompanionClientState } from "@gecx/companion-kit/replay";
import { useRef } from "react";

import type { ChromeView, ProvisionalTranscriptTurn } from "../../state/conversationState";
import {
  TURN_PENDING_METADATA_KEY,
  TURN_SPEAKER_METADATA_KEY,
  TURN_TIME_METADATA_KEY,
} from "./TurnTail";
import { TURN_TRANSLATION_METADATA_KEY, type TurnTranslationData } from "./TurnTranslation";

type TranscriptTurn = ChromeView["transcript"][number];
type Translations = NonNullable<CompanionClientState["translations"]>;

interface TranslationLookupOptions {
  isLatestTurn?: boolean;
  settledWhileOff?: boolean;
}

export function translationOf(
  message: TranscriptTurn,
  translations: Translations,
  translationActive: boolean,
  options?: boolean | TranslationLookupOptions,
): TurnTranslationData | undefined {
  const turnMeta = message as TranscriptTurn & {
    interim?: boolean;
    translationPending?: boolean;
  };
  if (turnMeta.interim) {
    return undefined;
  }
  const direct = translations[message.messageId];
  const matched =
    direct ??
    Object.values(translations).find((item) => {
      const candidate = item as { originalText?: string };
      return (
        Boolean(candidate.originalText) &&
        candidate.originalText?.trim() === message.text.trim()
      );
    });
  if (matched) {
    return {
      state: "translated",
      text: matched.translatedText,
      targetLanguage: matched.targetLanguage,
    };
  }
  if (!translationActive) {
    return undefined;
  }
  if (
    (message.authorRole as string) === "virtual_agent" ||
    message.messageId.startsWith("stage-")
  ) {
    return undefined;
  }
  if (turnMeta.translationPending === false) {
    return undefined;
  }
  const isLatestTurn =
    typeof options === "boolean" ? options : (options?.isLatestTurn ?? true);
  const settledWhileOff =
    typeof options === "object" && options !== null
      ? Boolean(options.settledWhileOff)
      : false;
  if (settledWhileOff) {
    return undefined;
  }
  if (!isLatestTurn && turnMeta.translationPending !== true) {
    return undefined;
  }
  return { state: "pending" };
}

export function useTranscriptRuntime(
  chrome: ChromeView,
  translations: Translations = {},
  /** Whether live translation is configured for this conversation. The
   * host knows (profile config); when omitted, inferred from any
   * translation having arrived. */
  translationActive?: boolean,
  provisionalTranscripts: readonly ProvisionalTranscriptTurn[] = [],
): AssistantRuntime {
  const active = translationActive ?? Object.keys(translations).length > 0;
  const settledWhileOffRef = useRef<Set<string>>(new Set());
  if (chrome.transcript.length === 0) {
    settledWhileOffRef.current.clear();
  } else if (!active) {
    for (const turn of chrome.transcript) {
      settledWhileOffRef.current.add(turn.messageId);
    }
  }

  const convertMessage = (
    message: TranscriptTurn | ProvisionalTranscriptTurn,
    index: number,
  ): ThreadMessageLike => {
    const provisional = "final" in message;
    const isLatestCommitted = !provisional && index === chrome.transcript.length - 1;
    const settledWhileOff =
      !provisional && settledWhileOffRef.current.has(message.messageId);
    const translation = provisional
      ? undefined
      : translationOf(message, translations, active, {
          isLatestTurn: isLatestCommitted,
          settledWhileOff,
        });
    const custom: Record<string, unknown> = provisional
      ? {
          [TURN_PENDING_METADATA_KEY]: message.final ? "Finalizing" : "Speaking",
          [TURN_SPEAKER_METADATA_KEY]: message.authorRole,
        }
      : {
          [TURN_TIME_METADATA_KEY]: message.occurredAt,
          [TURN_SPEAKER_METADATA_KEY]: message.authorRole,
          ...("deliveryFailed" in message && message.deliveryFailed
            ? { [TURN_PENDING_METADATA_KEY]: "Not delivered" }
            : {}),
        };
    if (translation) {
      custom[TURN_TRANSLATION_METADATA_KEY] = translation;
    }
    // Escape leading `<digits>. ` so Markdown never treats a spoken number
    // (e.g. "45167. My date of birth is...") as an <ol start="45167"> list item
    // whose list marker renders outside the left edge of the bubble.
    const safeText = message.text.replace(/^(\s*\d+)\.\s+/gm, "$1\\. ");
    return {
      id: provisional ? `voice-draft-${message.authorRole}` : message.messageId,
      role: message.authorRole === "human_agent" ? "user" : "assistant",
      content: [{ type: "text", text: safeText }],
      metadata: { custom },
    };
  };

  // The durable event can arrive before or after the socket final. Join
  // identities, never text: repeated speech is a valid new turn.
  const messages = [
    ...chrome.transcript,
    ...provisionalTranscripts.filter(
      (draft) =>
        draft.text.trim() &&
        !chrome.transcript.some((turn) => turn.messageId === draft.messageId),
    ),
  ];

  return useExternalStoreRuntime<ThreadMessage>({
    // Supply the complete snapshot so removed drafts (and Replay rewind)
    // cannot survive as alternate branches in assistant-ui's repository.
    messageRepository: ExportedMessageRepository.fromArray(messages.map(convertMessage)),
    isRunning: false,
    onNew: async () => {
      // Turns are sent speaker-explicitly via the dual composer, never
      // through the thread's default send path.
    },
  });
}
