// REQ-B6b-f: on a tool-running caller turn the provider re-emits every
// contributing guidance card as a NEW `proactive_guidance` surface — same
// title, fresh guidanceId (docs/reference/qa-log.md UIM-74, UIM-78; UAT run 3
// 2026-09-07 ended a four-turn call with four "Claim documentation" copies
// and two "Confirm before a consequential action" copies on the native
// panel). The host folds those copies back to one card per title. Pure
// grouping edge cases live in foldGuidanceFeed.test.ts; this exercises the
// actual render.
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { CompanionClientState, GuidanceItem } from "@gecx/companion-kit";

import { ProactiveFeed } from "./ProactiveFeed";

function makeAssist(overrides: Partial<CompanionClientState> = {}): CompanionClientState {
  return {
    conversationId: "call-123",
    lastSequence: 1,
    lastCommittedTurnIndex: -1,
    seenEventIds: {},
    isStreaming: false,
    isGenerating: false,
    guidances: [],
    workflow: null,
    reactiveThread: [],
    operations: {},
    pendingGates: {},
    executedTools: [],
    toolExecutions: [],
    blackboard: {},
    smartReplies: [],
    summary: null,
    translations: {},
    statuses: [],
    callSession: null,
    ...overrides,
  };
}

function makeGuidance(overrides: Partial<GuidanceItem> & { id: string }): GuidanceItem {
  return {
    title: "Claim documentation: what's missing",
    ...overrides,
  };
}

test("three same-title re-fires render one card, newest position, marked updated x3", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g3-newest", suggestedReply: undefined }),
    makeGuidance({ id: "g2", suggestedReply: { text: "Please send the itemized receipt." } }),
    makeGuidance({ id: "g1-oldest", suggestedReply: { text: "stale reply" } }),
  ];

  render(<ProactiveFeed assist={makeAssist({ guidances })} />);

  expect(screen.getAllByRole("heading", { name: "Claim documentation: what's missing" })).toHaveLength(1);
  expect(screen.getByText("updated ×3")).toBeInTheDocument();
  expect(screen.getByText("Please send the itemized receipt.")).toBeInTheDocument();
  expect(screen.queryByText("stale reply")).not.toBeInTheDocument();
});

test("current guidance exposes earlier titles through history navigation", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "wrap-up-1", title: "Wrap-up: summarize" }),
    makeGuidance({ id: "claim-1", title: "Claim documentation: what's missing" }),
  ];

  render(<ProactiveFeed assist={makeAssist({ guidances })} />);

  expect(screen.getByRole("heading", { name: "Wrap-up: summarize" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Claim documentation: what's missing" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Earlier guidance" }));
  expect(screen.getByRole("heading", { name: "Claim documentation: what's missing" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Return to current" }));
  expect(screen.getByRole("heading", { name: "Wrap-up: summarize" })).toBeInTheDocument();
  expect(screen.queryByText(/updated ×/)).not.toBeInTheDocument();
});

test("a re-fire carrying a fresh reply replaces the old one shown", () => {
  const guidances: GuidanceItem[] = [
    makeGuidance({ id: "g2-newest", suggestedReply: { text: "reply-NEW" } }),
    makeGuidance({ id: "g1-oldest", suggestedReply: { text: "reply-OLD" } }),
  ];

  render(<ProactiveFeed assist={makeAssist({ guidances })} />);

  expect(screen.getByText("reply-NEW")).toBeInTheDocument();
  expect(screen.queryByText("reply-OLD")).not.toBeInTheDocument();
});


test("reading earlier guidance survives a new arrival and rewind removes future guidance", () => {
  const first = makeGuidance({ id: "first", title: "First guidance" });
  const second = makeGuidance({ id: "second", title: "Second guidance" });
  const third = makeGuidance({ id: "third", title: "Third guidance" });
  const view = (guidances: GuidanceItem[], selectionKey = 0) => <ProactiveFeed assist={makeAssist({ guidances })} selectionKey={selectionKey} />;
  const { rerender } = render(view([second, first]));
  fireEvent.click(screen.getByRole("button", { name: "Earlier guidance" }));
  rerender(view([third, second, first]));
  expect(screen.getByRole("heading", { name: "First guidance" })).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Third guidance" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Return to current" }));
  expect(screen.getByRole("heading", { name: "Third guidance" })).toBeVisible();
  rerender(view([first], 1));
  expect(screen.getByRole("heading", { name: "First guidance" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Earlier guidance" })).not.toBeInTheDocument();
});
