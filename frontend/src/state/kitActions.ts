// The one place cockpit actions map onto the kit client. Both the
// catalog's scenario replay and the demo portal's director use this; the
// live console (M6) will too, over an SSE-transport client.
import type { HeadlessCompanionClient } from "@gecx/companion-kit";

import type { CockpitActions } from "../cockpit/CockpitGrid";

export function buildKitActions(client: HeadlessCompanionClient): CockpitActions {
  return {
    onAsk: (question) => void client.ask(question),
    onGenerateSummary: () => client.generateSummary(),
    onUseReply: (suggestionId, text) => { if (suggestionId) void client.markSuggestionUsed(suggestionId, text); },
    onFeedback: (suggestionId, rating, reasonCode) =>
      void client.submitFeedback(suggestionId, rating, reasonCode),
    // A freeform note rides the kit's editedText field; the control only
    // offers it from the thumbs-down path, so UNHELPFUL is honest.
    onComment: (suggestionId, editedText) =>
      void client.submitFeedback(suggestionId, "UNHELPFUL", undefined, editedText),
    onDecideGate: (gateId, approved, overrides) => client.confirmGate(gateId, approved, overrides),
  };
}
