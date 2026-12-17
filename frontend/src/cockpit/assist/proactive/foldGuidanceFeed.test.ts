// REQ-B6b-f: the provider re-emits every contributing card as a NEW
// `proactive_guidance` surface on a tool-running turn (docs/reference/qa-log.md
// UIM-74, UIM-78) — same title, fresh guidanceId, usually a stale or empty
// suggestedReply. These tests exercise the pure fold in isolation from
// rendering; ProactiveFeed.test.tsx covers the "updated ×N" marker itself.
import { expect, test } from "vitest";

import type {
  GuidanceItem,
  ToolExecutionRecord,
} from "@gecx/companion-kit/replay";

import { foldGuidanceFeed } from "./foldGuidanceFeed";

function makeGuidance(overrides: Partial<GuidanceItem> & { id: string }): GuidanceItem {
  return {
    title: "Claim documentation: what's missing",
    ...overrides,
  };
}

function makeExecution(overrides: Partial<ToolExecutionRecord> & { executionId: string }): ToolExecutionRecord {
  return {
    displayName: "order_new_card",
    state: "COMPLETED",
    ...overrides,
  };
}

test("three same-title copies fold to one card at the newest position, marked updated x3", () => {
  // Newest first, matching how `assist.guidances` arrives (ProactiveFeed's
  // header comment: "stacked, newest first").
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g3-newest", suggestedReply: undefined }),
    makeGuidance({ id: "g2", suggestedReply: { text: "reply-B" } }),
    makeGuidance({ id: "g1-oldest", suggestedReply: { text: "reply-A" } }),
  ];

  const folded = foldGuidanceFeed(guidances, []);

  expect(folded).toHaveLength(1);
  expect(folded[0]?.updateCount).toBe(3);
  // Position/identity: the newest copy's id is the one shown, so
  // feedback/used-suggestion calls attribute to a real guidance id.
  expect(folded[0]?.guidance.id).toBe("g3-newest");
  // The newest copy's suggestedReply was empty; the most recent copy that
  // had one (g2, not the even-older g1) is kept.
  expect(folded[0]?.guidance.suggestedReply?.text).toBe("reply-B");
});

test("a copy whose newest suggestedReply is non-empty is not overridden by an older reply", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g2-newest", suggestedReply: { text: "reply-NEW" } }),
    makeGuidance({ id: "g1-oldest", suggestedReply: { text: "reply-OLD" } }),
  ];

  const folded = foldGuidanceFeed(guidances, []);

  expect(folded).toHaveLength(1);
  expect(folded[0]?.guidance.suggestedReply?.text).toBe("reply-NEW");
});

test("tool executions attached across copies resolve to their latest state, shown once", () => {
  // UIM-74: a re-fired card carries a tool call frozen at an earlier
  // state; `assist.toolExecutions` (the kit's upsert-by-id view) always
  // holds the latest one.
  const staleExecution = makeExecution({ executionId: "exec-1", state: "NEEDS_CONFIRMATION" });
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g2-newest", toolExecutions: [staleExecution] }),
    makeGuidance({ id: "g1-oldest", toolExecutions: [staleExecution] }),
  ];
  const latestToolExecutions: ToolExecutionRecord[] = [
    makeExecution({ executionId: "exec-1", state: "COMPLETED" }),
  ];

  const folded = foldGuidanceFeed(guidances, latestToolExecutions);

  expect(folded).toHaveLength(1);
  expect(folded[0]?.guidance.toolExecutions).toHaveLength(1);
  expect(folded[0]?.guidance.toolExecutions?.[0]?.state).toBe("COMPLETED");
});

test("distinct tool executions across copies union rather than overwrite", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g2-newest", toolExecutions: [makeExecution({ executionId: "exec-2" })] }),
    makeGuidance({ id: "g1-oldest", toolExecutions: [makeExecution({ executionId: "exec-1" })] }),
  ];
  const latestToolExecutions: ToolExecutionRecord[] = [
    makeExecution({ executionId: "exec-1" }),
    makeExecution({ executionId: "exec-2" }),
  ];

  const folded = foldGuidanceFeed(guidances, latestToolExecutions);

  expect(folded).toHaveLength(1);
  expect(folded[0]?.guidance.toolExecutions?.map((execution) => execution.executionId)).toEqual([
    "exec-2",
    "exec-1",
  ]);
});

test("two different titles render two cards, in newest-first order", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "wrap-up-1", title: "Wrap-up: summarize" }),
    makeGuidance({ id: "claim-1", title: "Claim documentation: what's missing" }),
  ];

  const folded = foldGuidanceFeed(guidances, []);

  expect(folded).toHaveLength(2);
  expect(folded.map((entry) => entry.guidance.id)).toEqual(["wrap-up-1", "claim-1"]);
  expect(folded.every((entry) => entry.updateCount === 1)).toBe(true);
});

test("falls back to instructionSource.playbookName, then id, when title is missing", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({
      id: "g2-newest",
      title: "",
      instructionSource: { playbookName: "confirm-before-action" },
    }),
    makeGuidance({
      id: "g1-oldest",
      title: "",
      instructionSource: { playbookName: "confirm-before-action" },
    }),
  ];

  const folded = foldGuidanceFeed(guidances, []);

  expect(folded).toHaveLength(1);
  expect(folded[0]?.updateCount).toBe(2);
});
