// The assistant-ui external-store binding for the reactive companion
// chat. The kit reducer owns everything here since G15/G15-R1: the
// reactive thread carries the operator's own questions
// (`operator_inquiry`) in stream order, and `isGenerating` derives
// from the kit's per-operation map, so it holds under overlapping
// operations.
import type { AssistantRuntime, ThreadMessageLike } from "@assistant-ui/react";
import { useCompanionChatRuntime as useKitChatRuntime } from "@gecx/companion-kit/assistant-ui/state";
import type { CompanionClientState, ReactiveMessage } from "@gecx/companion-kit/replay";

import { answerProvenanceMetadata, type AnswerProvenance } from "./AnswerProvenance";

/** REQ-I11b: every assistant answer carries a provenance footer — grounded
 * by tool(s), by source count, or (honest "unverified" marker) neither.
 * Tool display names only; never raw parameters or results (G2). */
function provenanceOf(message: ReactiveMessage): AnswerProvenance {
  const toolExecutions = message.toolExecutions ?? [];
  if (toolExecutions.length > 0) {
    return { kind: "tools", toolNames: toolExecutions.map((execution) => execution.displayName) };
  }
  const grounding = message.grounding ?? [];
  if (grounding.length > 0) {
    return { kind: "sources", count: grounding.length };
  }
  return { kind: "unverified" };
}

function toMarkdown(message: ReactiveMessage): string {
  const sources =
    message.grounding && message.grounding.length > 0
      ? "\n\n**Sources**\n" +
        message.grounding
          .map((entry) => (entry.uri ? `- [${entry.title}](${entry.uri})` : `- ${entry.title}`))
          .join("\n")
      : "";
  const toolExecutions = message.toolExecutions ?? [];
  const tools =
    toolExecutions.length > 0
      ? "\n\n" +
        toolExecutions
          .map(
            (execution) =>
              `\`${execution.displayName}\` — ${execution.state.replace(/_/g, " ").toLowerCase()}`,
          )
          .join("\n")
      : "";
  return `${message.content}${sources}${tools}`;
}

const convertMessage = (message: ReactiveMessage): ThreadMessageLike => {
  const isAssistant = message.role === "assistant";
  return {
    id: message.id,
    role: isAssistant ? "assistant" : "user",
    content: [{ type: "text", text: toMarkdown(message) }],
    ...(isAssistant ? { metadata: answerProvenanceMetadata(provenanceOf(message)) } : {}),
  };
};

export function useCompanionChatRuntime(
  assist: CompanionClientState,
  onAsk?: (question: string) => void,
): AssistantRuntime {
  return useKitChatRuntime(assist, onAsk, { convertMessage });
}
