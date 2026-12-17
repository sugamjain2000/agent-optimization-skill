import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ConfirmationGate } from "@gecx/companion-kit/replay";
import { SmartReplies } from "./SmartReplies";
import { GateCard } from "./GateCard";

test("replies show supplied confidence, including zero, without inventing missing confidence", () => {
  render(<SmartReplies replies={[
    { replyId: "one", text: "First reply", confidence: 0.93 },
    { replyId: "two", text: "Second reply", confidence: 0 },
    { replyId: "three", text: "No supplied confidence" },
  ]} />);
  expect(screen.getByRole("button", { name: /First reply/ })).toHaveTextContent("Confidence 0.93");
  expect(screen.getByRole("button", { name: /Second reply/ })).toHaveTextContent("Confidence 0.00");
  expect(screen.getByRole("button", { name: "No supplied confidence" })).not.toHaveTextContent("Confidence");
});

const gate: ConfirmationGate = { id: "gate", timestamp: "2026-09-07T00:00:00Z", gateId: "gate", executionId: "fee", actionDescription: "Waive change fee", status: "PENDING", riskLevel: "HIGH" };
test("confirmation shows supplied risk and omits an absent risk without changing decisions", () => {
  const { rerender } = render(<GateCard gate={gate} />);
  expect(screen.getByText("High risk")).toBeVisible();
  expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
  rerender(<GateCard gate={{ ...gate, riskLevel: null }} />);
  expect(screen.queryByText(/risk/i)).not.toBeInTheDocument();
});
