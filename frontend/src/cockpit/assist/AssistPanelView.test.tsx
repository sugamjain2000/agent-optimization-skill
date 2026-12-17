import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { createInitialState } from "@gecx/companion-kit/replay";
import { DemoFocusContext, type DemoFocusTarget } from "@/demo-mode/DemoFocus";
import { AssistPanelView } from "./AssistPanelView";

test("manual tab inspection survives ordinary updates and new checkpoints restore their requested tab", () => {
  const target: DemoFocusTarget = { surface: "summary" };
  const view = (count: number, focus = target) => <DemoFocusContext.Provider value={focus}><AssistPanelView assist={{ ...createInitialState("test"), toolExecutions: Array.from({ length: count }, (_, i) => ({ executionId: `tool-${i}`, displayName: `Tool ${i}`, state: "COMPLETED" as const })) }} reactiveChat={<p>Chat</p>} readOnly /></DemoFocusContext.Provider>;
  const { rerender } = render(view(0));
  fireEvent.click(screen.getByRole("tab", { name: "Tool history" }));
  rerender(view(1));
  expect(screen.getByRole("tab", { name: "Tool history" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "Assistant" }));
  expect(screen.queryByLabelText("New tool activity")).not.toBeInTheDocument();
  rerender(view(2));
  expect(screen.getByLabelText("New tool activity")).toBeInTheDocument();
  rerender(view(2, { surface: "summary" }));
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
});

test("switches to summary tab once on ended, preserving subsequent manual tab changes", () => {
  const assist = createInitialState("call-1");
  const view = (callStage?: string, key = "call-1") => (
    <AssistPanelView
      assist={assist}
      reactiveChat={<p>Chat</p>}
      selectionKey={key}
      callStage={callStage}
    />
  );
  const { rerender } = render(view("active_text"));
  expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");

  // Transitions to ended -> automatically switches to Summary
  rerender(view("ended"));
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");

  // Agent manually switches to Assistant
  fireEvent.click(screen.getByRole("tab", { name: "Assistant" }));
  expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");

  // Subsequent render with ended remains on Assistant (not forced back)
  rerender(view("ended"));
  expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");

  // New call resets transition marker
  rerender(view("active_text", "call-2"));
  expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");
  rerender(view("ended", "call-2"));
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
});
