import { describe, expect, it, vi } from "vitest";

import { buildKitActions } from "./kitActions";

import type { HeadlessCompanionClient } from "@gecx/companion-kit";

describe("buildKitActions", () => {
  it("delegates inquiry, summary, feedback, and gate actions to the client", () => {
    const ask = vi.fn().mockResolvedValue(undefined);
    const generateSummary = vi.fn().mockResolvedValue(undefined);
    const markSuggestionUsed = vi.fn().mockResolvedValue(undefined);
    const submitFeedback = vi.fn().mockResolvedValue(undefined);
    const confirmGate = vi.fn().mockResolvedValue(undefined);

    const client = {
      ask,
      generateSummary,
      markSuggestionUsed,
      submitFeedback,
      confirmGate,
    } as unknown as HeadlessCompanionClient;

    const actions = buildKitActions(client);
    actions.onAsk?.("What is the plan deductible?");
    actions.onGenerateSummary?.();
    actions.onUseReply?.("sug_1", "Let me check that.");
    actions.onFeedback?.("sug_1", "HELPFUL");
    actions.onComment?.("sug_1", "Outdated reference");
    void actions.onDecideGate?.("gate_1", true);

    expect(ask).toHaveBeenCalledWith("What is the plan deductible?");
    expect(generateSummary).toHaveBeenCalledOnce();
    expect(markSuggestionUsed).toHaveBeenCalledWith("sug_1", "Let me check that.");
    expect(submitFeedback).toHaveBeenCalledWith("sug_1", "HELPFUL", undefined);
    expect(submitFeedback).toHaveBeenCalledWith("sug_1", "UNHELPFUL", undefined, "Outdated reference");
    expect(confirmGate).toHaveBeenCalledWith("gate_1", true, undefined);
  });
});
