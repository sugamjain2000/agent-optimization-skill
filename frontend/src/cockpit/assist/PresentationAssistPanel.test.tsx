import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { foldAssist, type CompanionClientState } from "@/state/companionState";
import type { CompanionEnvelopeV1 } from "@gecx/companion-kit/replay";
import type { AppliedAction } from "@/hosts/replay/presentation/types";
import { PresentationAssistPanel } from "./PresentationAssistPanel";

const assist: CompanionClientState = {
  ...foldAssist([]),
  guidances: [{ id: "guidance", title: "Review the appointment", suggestedAction: { guideline: "Confirm the patient's agreement.", state: "NOT_STARTED" } }],
  summary: { resolution: "Appointment confirmed." },
};

test("a sources cue inspects the reactive answer when no proactive source card exists", async () => {
  const onError = vi.fn();
  const props = { events: [], replayKey: 0, onError,
    assist: { ...assist, guidances: [], reactiveThread: [{ id: "answer", role: "assistant" as const, content: "The example policy uses standard delivery.", timestamp: "2026-09-09T00:00:00Z", grounding: [{ title: "Delivery policy", uri: "https://example.com/policy" }] }] },
  };
  const { rerender } = render(<PresentationAssistPanel {...props} actions={[]} />);
  await screen.findByRole("link", { name: "Delivery policy" });
  rerender(<PresentationAssistPanel {...props} actions={[
    { id: "tab", action: { kind: "tab", target: "reactive" } },
    { id: "sources", action: { kind: "expand", target: "sources" } },
  ]} />);
  await waitFor(() => expect(screen.getByText("Sources: 1").closest("[data-presentation-sources]")).toHaveAttribute("data-replay-interaction", "active"));
  expect(onError).not.toHaveBeenCalled();
});

test("proactive guidance and the reactive composer stay visible together", () => {
  render(<PresentationAssistPanel assist={assist} events={[]} replayKey={0} actions={[]} />);
  expect(screen.getByText("Confirm the patient's agreement.")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Message your Companion" })).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Message your Companion" })).toBeDisabled();
  expect(screen.getByRole("separator")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Summary" }));
  expect(screen.getByText("Appointment confirmed.")).toBeVisible();
  expect(screen.getByText("Confirm the patient's agreement.")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Assistant" }));
  expect(screen.getByRole("textbox", { name: "Message your Companion" })).toBeVisible();
});

test("authored navigation restores the lower panel without hiding proactive guidance", () => {
  const props = { assist, events: [], replayKey: 0 };
  const actions: AppliedAction[] = [{ id: "summary", action: { kind: "tab", target: "summary" } }];
  const { rerender } = render(<PresentationAssistPanel {...props} actions={actions} />);
  const proactive = screen.getByRole("region", { name: "Proactive assistance" });
  const reactive = screen.getByRole("region", { name: "Reactive assistant" });
  expect(within(proactive).getByText("Confirm the patient's agreement.")).toBeVisible();
  expect(within(reactive).getByText("Appointment confirmed.")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Tool history" }));
  rerender(<PresentationAssistPanel {...props} replayKey={1} actions={actions} />);
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
  rerender(<PresentationAssistPanel {...props} replayKey={2} actions={[]} />);
  expect(screen.getByRole("textbox", { name: "Message your Companion" })).toBeVisible();
  expect(proactive).toBeVisible();
});


test("new guidance replaces the focal card while history stays available and rewind restores it", () => {
  const previous = assist.guidances[0];
  if (!previous) throw new Error("fixture guidance missing");
  const newest = { ...previous, id: "newest", title: "Read back the plan", suggestedAction: { ...previous.suggestedAction!, guideline: "Read back the new time." } };
  const props = { events: [], replayKey: 0, actions: [] };
  const { rerender } = render(<PresentationAssistPanel {...props} assist={{ ...assist, guidances: [newest, previous] }} />);
  expect(screen.getByText("Read back the new time.")).toBeVisible();
  expect(screen.queryByText("Confirm the patient's agreement.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Earlier guidance" }));
  expect(screen.queryByText("Read back the new time.")).not.toBeInTheDocument();
  expect(screen.getByText("Confirm the patient's agreement.")).toBeVisible();
  rerender(<PresentationAssistPanel {...props} replayKey={1} assist={assist} />);
  expect(screen.getByText("Confirm the patient's agreement.")).toBeVisible();
  expect(screen.queryByText("Read back the new time.")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Earlier guidance" })).not.toBeInTheDocument();
});


test("current guidance contains its source and collapsed supporting context in one card", () => {
  const guidance = {
    ...assist.guidances[0]!,
    knowledgeSources: [{ title: "Appointment policy", snippets: ["The recorded appointment instructions."] }],
    instructionSource: { displayName: "Appointment review", actions: ["Check the appointment details."] },
  };
  render(<PresentationAssistPanel assist={{ ...assist, guidances: [guidance], blackboard: { appointment: "Friday morning" } }} events={[]} replayKey={0} actions={[]} />);
  const proactive = screen.getByRole("region", { name: "Proactive assistance" });
  const card = within(proactive).getAllByRole("article")[0]!;
  expect(within(card).getByText("Appointment policy")).toBeVisible();
  expect(within(card).getByText("Supporting context")).toBeVisible();
  expect(within(card).getByText("Guidance details")).not.toBeVisible();
  expect(screen.queryByText("Collected context")).not.toBeInTheDocument();
  fireEvent.click(within(card).getByText("Appointment policy"));
  expect(within(card).getByText("The recorded appointment instructions.")).toBeVisible();
  fireEvent.click(within(card).getByText("Supporting context"));
  expect(within(card).getByText("Guidance details")).toBeVisible();
  expect(screen.queryByText("Friday morning")).not.toBeInTheDocument();
});

test("workflow is primary and guidance remains scoped to its active step", () => {
  const workflow = {
    workflowId: "care", workflowDisplayName: "Care coordination", executionState: "RUNNING" as const, activeStepId: "assess",
    steps: [
      { stepId: "assess", stepTitle: "Assess symptoms", state: "ACTIVE" as const },
      { stepId: "review", stepTitle: "Review the plan", state: "NOT_STARTED" as const, description: "Review the proposed plan." },
    ],
  };
  const envelope = (payload: CompanionEnvelopeV1["payload"], sequence: number): CompanionEnvelopeV1 => ({
    schemaVersion: "companion_event_v1", eventId: `event-${sequence}`, conversationId: "test", sequence, occurredAt: "2026-09-09T12:00:00Z", kind: payload.type === "workflow_state" ? "workflow.update" : "companion.surface.upsert", payload,
  });
  const events = [envelope({ type: "workflow_state", workflow }, 1), envelope({ type: "proactive_guidance", guidanceId: "guidance", title: "Review the appointment" }, 2)];
  const props = { events, replayKey: 0, actions: [] };
  const { rerender } = render(<PresentationAssistPanel {...props} assist={{ ...assist, workflow }} />);
  const card = screen.getByRole("article", { name: "Workflow" });
  expect(within(card).getByRole("list", { name: "Workflow steps" })).toBeVisible();
  expect(within(card).getByText("Step 1 of 2")).toBeVisible();
  expect(within(card).getByText("Confirm the patient's agreement.")).toBeVisible();
  expect(screen.queryByText("Workflow details")).not.toBeInTheDocument();
  const nextWorkflow = { ...workflow, activeStepId: "review", steps: [{ ...workflow.steps[0]!, state: "DONE" as const }, { ...workflow.steps[1]!, state: "ACTIVE" as const }] };
  rerender(<PresentationAssistPanel {...props} events={[...events, envelope({ type: "workflow_state", workflow: nextWorkflow }, 3)]} assist={{ ...assist, workflow: nextWorkflow }} />);
  expect(within(card).getByText("Step 2 of 2")).toBeVisible();
  expect(within(card).getByText("Review the proposed plan.")).toBeVisible();
  expect(screen.queryByText("Confirm the patient's agreement.")).not.toBeInTheDocument();
  rerender(<PresentationAssistPanel {...props} assist={{ ...assist, workflow }} />);
  expect(within(card).getByText("Step 1 of 2")).toBeVisible();
  expect(within(card).getByText("Confirm the patient's agreement.")).toBeVisible();
});

test("summary opens empty, creates on its cue, then reveals the result and resets on rewind", () => {
  const props = { assist: { ...assist, summary: null }, events: [], replayKey: 0 };
  const actions: AppliedAction[] = [{ id: "open", action: { kind: "tab", target: "summary" } }];
  const { rerender } = render(<PresentationAssistPanel {...props} actions={actions} />);
  expect(screen.getByRole("button", { name: "Create summary" })).toBeEnabled();
  expect(screen.queryByText("Appointment confirmed.")).not.toBeInTheDocument();
  const requested: AppliedAction[] = [...actions, { id: "create", action: { kind: "create-summary" } }];
  rerender(<PresentationAssistPanel {...props} actions={requested} />);
  expect(screen.getByRole("button", { name: "Creating summary…" })).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("Preparing the conversation summary");
  rerender(<PresentationAssistPanel {...props} assist={assist} actions={requested} />);
  expect(screen.getByText("Appointment confirmed.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Creating summary…" })).not.toBeInTheDocument();
  rerender(<PresentationAssistPanel {...props} replayKey={1} actions={actions} />);
  expect(screen.getByRole("button", { name: "Create summary" })).toBeEnabled();
  expect(screen.queryByText("Appointment confirmed.")).not.toBeInTheDocument();
});

test("tool activity clears on inspection, flags status updates, and resets on rewind", () => {
  const tool = { executionId: "lab", displayName: "Lab availability", state: "RUNNING" as const };
  const props = { replayKey: 0, actions: [] };
  const event = (sequence: number) => ({ schemaVersion: "companion_event_v1" as const, eventId: `e${sequence}`, conversationId: "demo", sequence, occurredAt: "2026-09-09T00:00:00Z", kind: "companion.surface.upsert" as const, payload: { type: "tool_execution" as const, execution: tool } });
  const { rerender } = render(<PresentationAssistPanel {...props} events={[event(1)]} assist={{ ...assist, toolExecutions: [tool] }} />);
  expect(screen.getByLabelText("New tool activity")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: /Tool history/ }));
  expect(screen.queryByLabelText("New tool activity")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "Assistant" }));
  rerender(<PresentationAssistPanel {...props} events={[event(2)]} assist={{ ...assist, toolExecutions: [{ ...tool, state: "COMPLETED" }] }} />);
  expect(screen.getByLabelText("New tool activity")).toBeVisible();
  rerender(<PresentationAssistPanel {...props} replayKey={1} events={[]} assist={{ ...assist, toolExecutions: [] }} />);
  expect(screen.queryByLabelText("New tool activity")).toBeNull();
  expect(screen.getByRole("list", { name: "Companion capabilities" })).toBeVisible();
});
