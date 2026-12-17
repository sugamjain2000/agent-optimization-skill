// Live translation rendering for transcript turns, matching the product:
// the original utterance stays primary (it is transcript truth), and the
// translation renders inside the same bubble below a labeled divider —
// original on top, translated text (or a spinner while pending) below.
//
// TurnTranslationData is a UI view-model type over the kit's wire shape
// (gap G14, closed): the kit delivers a
// `translation` event keyed by messageId into `state.translations`;
// pending is client-inferred (turn present, translation absent) and
// re-emissions are latest-wins. The chrome fold (migration M3) joins
// those facts onto turns and hands them to the thread through message
// metadata under TURN_TRANSLATION_METADATA_KEY.
import { useAuiState } from "@assistant-ui/react";
import { Languages, Loader2 } from "lucide-react";

export type TurnTranslationData = {
  state: "pending" | "translated" | "failed";
  /** Present when state is "translated". */
  text?: string;
  /** BCP-47 tag of the language translated INTO, when known (e.g. "en"). */
  targetLanguage?: string;
};

export const TURN_TRANSLATION_METADATA_KEY = "turnTranslation";

/** Builds the ThreadMessageLike metadata that carries a turn translation. */
export function turnTranslationMetadata(translation: TurnTranslationData) {
  return { custom: { [TURN_TRANSLATION_METADATA_KEY]: translation } };
}

function readTranslation(
  custom: Record<string, unknown> | undefined,
): TurnTranslationData | undefined {
  const value = custom?.[TURN_TRANSLATION_METADATA_KEY];
  return value ? (value as TurnTranslationData) : undefined;
}

/** MessageTail slot component: renders nothing on untranslated turns. */
export function TurnTranslation() {
  const translation = useAuiState((s) => readTranslation(s.message.metadata.custom));
  if (!translation) return null;

  return (
    <div className="border-border/60 mt-1.5 border-t pt-1.5">
      <p className="text-muted-foreground flex items-center gap-1 text-overline font-medium tracking-wide uppercase">
        <Languages className="size-3" aria-hidden />
        <span>Translation</span>
        {translation.targetLanguage ? (
          <span className="normal-case">· {translation.targetLanguage}</span>
        ) : null}
      </p>
      {translation.state === "pending" ? (
        <Loader2
          className="text-muted-foreground mt-1 size-3.5 animate-spin"
          role="status"
          aria-label="Translating"
        />
      ) : translation.state === "failed" ? (
        <p className="text-muted-foreground mt-0.5">Translation unavailable.</p>
      ) : (
        <p className="mt-0.5">{translation.text}</p>
      )}
    </div>
  );
}
