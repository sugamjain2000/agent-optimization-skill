import { createInitialState } from "@gecx/companion-kit";
import type { CompanionClientState } from "@gecx/companion-kit";
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { ChromeView } from "../state/conversationState";
import { DemoFocus, DemoFocusContext, targetExists } from "./DemoFocus";

const EMPTY_CHROME: ChromeView = {
  transcript: [],
  modality: null,
  stage: null,
  failureCode: null,
  media: {},
  latestSequence: 0,
};

function assist(overrides: Partial<CompanionClientState> = {}): CompanionClientState {
  return { ...createInitialState("conv-target-exists-test"), ...overrides };
}

test("guidance target resolves only when that guidance id is present", () => {
  expect(targetExists({ surface: "guidance", entityId: "g-1" }, assist(), EMPTY_CHROME)).toBe(false);
  const present = assist({ guidances: [{ id: "g-1", title: "Guidance", contentId: "c-1" }] });
  expect(targetExists({ surface: "guidance", entityId: "g-1" }, present, EMPTY_CHROME)).toBe(true);
  expect(targetExists({ surface: "guidance", entityId: "g-2" }, present, EMPTY_CHROME)).toBe(false);
});

test("workflow target resolves against the current workflow id", () => {
  const state = assist({
    workflow: { workflowId: "wf-1", workflowDisplayName: "Workflow", executionState: "RUNNING", activeStepId: "s-1", steps: [] },
  });
  expect(targetExists({ surface: "workflow", entityId: "wf-1" }, state, EMPTY_CHROME)).toBe(true);
  expect(targetExists({ surface: "workflow", entityId: "wf-2" }, state, EMPTY_CHROME)).toBe(false);
});

test("gate and tools targets resolve by id in their respective maps", () => {
  const gateState = assist({
    pendingGates: { "gate-1": { id: "gate-1", gateId: "gate-1", executionId: "exec-1", actionDescription: "Do a thing", status: "PENDING", timestamp: "2026-09-06T00:00:00Z" } },
  });
  expect(targetExists({ surface: "gate", entityId: "gate-1" }, gateState, EMPTY_CHROME)).toBe(true);
  expect(targetExists({ surface: "gate", entityId: "missing" }, gateState, EMPTY_CHROME)).toBe(false);

  const toolState = assist({
    toolExecutions: [{ executionId: "exec-1", displayName: "Tool", state: "COMPLETED", truncated: false }],
  });
  expect(targetExists({ surface: "tools", entityId: "exec-1" }, toolState, EMPTY_CHROME)).toBe(true);
});

test("region targets (transcript, summary, sentiment, replies) ignore entityId and check presence", () => {
  expect(targetExists({ surface: "transcript" }, assist(), EMPTY_CHROME)).toBe(false);
  expect(
    targetExists({ surface: "transcript" }, assist(), {
      ...EMPTY_CHROME,
      transcript: [{ type: "human_message", messageId: "m-1", authorRole: "end_user", text: "hi", occurredAt: "2026-09-06T00:00:00Z" }],
    }),
  ).toBe(true);
  expect(targetExists({ surface: "summary" }, assist({ summary: { SITUATION: "..." } }), EMPTY_CHROME)).toBe(true);
  expect(targetExists({ surface: "summary" }, assist(), EMPTY_CHROME)).toBe(false);
  expect(targetExists({ surface: "sentiment" }, assist({ sentiment: { sentiment: "POSITIVE", score: 0.5 } }), EMPTY_CHROME)).toBe(true);
  expect(targetExists({ surface: "replies" }, assist({ smartReplies: [{ replyId: "r-1", text: "Reply" }] }), EMPTY_CHROME)).toBe(true);
});

test("DemoFocus highlights only the element matching the current context target", () => {
  render(
    <DemoFocusContext.Provider value={{ surface: "guidance", entityId: "g-1" }}>
      <DemoFocus surface="guidance" entityId="g-1"><span>Active</span></DemoFocus>
      <DemoFocus surface="guidance" entityId="g-2"><span>Inactive</span></DemoFocus>
    </DemoFocusContext.Provider>,
  );
  expect(screen.getByText("Active").closest('[data-demo-current="guidance"]')).not.toBeNull();
  expect(screen.getByText("Inactive").closest("[data-demo-current]")).toBeNull();
});
