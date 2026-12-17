import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { CompanionEnvelopeV1, CompanionPayload } from "@gecx/companion-kit/replay";
import { ReplayCallControls } from "./ReplayCallControls";

function event(sequence: number, payload: CompanionPayload): CompanionEnvelopeV1 {
  return { schemaVersion: "companion_event_v1", eventId: `event-${sequence}`, conversationId: "replay-test",
    sequence, occurredAt: `2026-09-10T10:00:${String(sequence * 10).padStart(2, "0")}Z`, kind: "conversation.state", payload };
}

test("disabled controls follow only the selected recorded prefix, including voice and rewind", () => {
  const events = [event(1, { type: "conversation_state", stage: "active_voice" }),
    event(2, { type: "participant_media", speaker: "ADVOCATE", state: "muted", muted: true }),
    event(3, { type: "conversation_state", stage: "ended" })];
  const click = vi.fn();
  const { rerender } = render(<div onClick={click}><ReplayCallControls events={events} /></div>);
  expect(screen.getByLabelText("Recorded call status")).toHaveTextContent("Ended · Voice · 00:20");
  for (const name of ["Start interaction", "End conversation", "Unmute"]) {
    const button = screen.getByRole("button", { name });
    expect(button).toBeDisabled();
    button.click();
  }
  expect(click).not.toHaveBeenCalled();
  rerender(<ReplayCallControls events={events.slice(0, 1)} />);
  expect(screen.getByLabelText("Recorded call status")).toHaveTextContent("Connected · Voice · 00:00");
  expect(screen.getByRole("button", { name: "Mute" })).toBeDisabled();
  rerender(<ReplayCallControls events={[]} />);
  expect(screen.getByLabelText("Recorded call status")).toHaveTextContent("Not started");
  expect(screen.queryByRole("button", { name: "Mute" })).not.toBeInTheDocument();
});

test("a transcript alone does not invent a connected call, channel or timer", () => {
  render(<ReplayCallControls events={[event(1, { type: "human_message", messageId: "m1", authorRole: "end_user", text: "Hello" })]} />);
  expect(screen.getByLabelText("Recorded call status")).toHaveTextContent("Call state not recorded");
  expect(screen.queryByText(/00:00|Connected/)).not.toBeInTheDocument();
});
