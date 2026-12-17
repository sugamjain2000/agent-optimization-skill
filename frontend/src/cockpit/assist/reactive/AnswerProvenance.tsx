// The reactive chat's MessageTail: a small provenance footer on every
// assistant answer bubble (REQ-I11b, honest testable version — no raw
// tool parameters or results here, display names only, event contract
// G2). Rides message metadata the same way TurnTail/TurnTranslation
// carry the transcript's per-turn annotations (see
// cockpit/transcript/TurnTranslation.tsx).
import { useAuiState } from "@assistant-ui/react";
import { Database, Info, Wrench } from "lucide-react";

export type AnswerProvenance =
  | { kind: "tools"; toolNames: string[] }
  | { kind: "sources"; count: number }
  | { kind: "unverified" };

const ANSWER_PROVENANCE_METADATA_KEY = "answerProvenance";

/** Builds the ThreadMessageLike metadata that carries an answer's provenance footer. */
export function answerProvenanceMetadata(provenance: AnswerProvenance) {
  return { custom: { [ANSWER_PROVENANCE_METADATA_KEY]: provenance } };
}

function readProvenance(
  custom: Record<string, unknown> | undefined,
): AnswerProvenance | undefined {
  const value = custom?.[ANSWER_PROVENANCE_METADATA_KEY];
  return value ? (value as AnswerProvenance) : undefined;
}

/** MessageTail slot component: renders nothing on messages with no provenance footer. */
export function AnswerProvenanceFooter() {
  const provenance = useAuiState((s) => readProvenance(s.message.metadata.custom));
  if (!provenance) return null;

  return (
    <p data-presentation-sources={provenance.kind === "sources" ? true : undefined} className="mt-1.5 flex items-center gap-1 text-xs text-muted-foreground">
      {provenance.kind === "tools" ? (
        <>
          <Wrench className="size-3 shrink-0" aria-hidden />
          <span>Grounded by {provenance.toolNames.join(", ")}</span>
        </>
      ) : provenance.kind === "sources" ? (
        <>
          <Database className="size-3 shrink-0" aria-hidden />
          <span>Sources: {provenance.count}</span>
        </>
      ) : (
        <>
          <Info className="size-3 shrink-0" aria-hidden />
          <span>Answered without a tool or source</span>
        </>
      )}
    </p>
  );
}
