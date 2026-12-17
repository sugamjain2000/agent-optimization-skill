import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { TurnComposers } from "./TurnComposers";

test("stages a reply for editing without sending or disturbing the caller's draft", () => {
  const send = vi.fn();
  const view = render(<TurnComposers onSendTurn={send} />);
  fireEvent.change(screen.getByRole("textbox", { name: "Caller message" }), { target: { value: "Caller draft" } });
  view.rerender(<TurnComposers onSendTurn={send} stagedReply={{ text: "Suggested response", nonce: "1" }} />);
  const agent = screen.getByRole("textbox", { name: "Agent message" });
  expect(agent).toHaveValue("Suggested response");
  expect(agent).toHaveFocus();
  expect(send).not.toHaveBeenCalled();
  fireEvent.change(agent, { target: { value: "Edited response" } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Agent" }));
  expect(send).toHaveBeenCalledExactlyOnceWith("human_agent", "Edited response");
  expect(agent).toHaveValue("");
  expect(screen.getByRole("textbox", { name: "Caller message" })).toHaveValue("Caller draft");
  view.rerender(<TurnComposers onSendTurn={send} stagedReply={{ text: "Suggested response", nonce: "2" }} />);
  expect(agent).toHaveValue("Suggested response");
});

test("keeps an edited reply when the host refuses an enqueue during retry", () => {
  const send = vi.fn().mockReturnValue(false);
  render(<TurnComposers onSendTurn={send} stagedReply={{ text: "Suggested", nonce: "1" }} />);
  const agent = screen.getByRole("textbox", { name: "Agent message" });
  fireEvent.change(agent, { target: { value: "Edited while earlier message needs retry" } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Agent" }));
  expect(agent).toHaveValue("Edited while earlier message needs retry");
  send.mockReturnValue(true);
  fireEvent.click(screen.getByRole("button", { name: "Send as Agent" }));
  expect(agent).toHaveValue("");
});

test("shows sending state while delivery is in flight, preserves focus, and leaves text on failed delivery", async () => {
  let resolveDelivery!: (value: boolean) => void;
  const deliveryPromise = new Promise<boolean>((resolve) => {
    resolveDelivery = resolve;
  });
  const send = vi.fn().mockReturnValue(deliveryPromise);
  render(<TurnComposers onSendTurn={send} />);
  const agent = screen.getByRole("textbox", { name: "Agent message" });
  fireEvent.change(agent, { target: { value: "Attempted turn" } });
  const sendButton = screen.getByRole("button", { name: "Send as Agent" });

  fireEvent.click(sendButton);
  expect(send).toHaveBeenCalledWith("human_agent", "Attempted turn");
  expect(agent).toHaveValue("Attempted turn");
  expect(agent).toHaveFocus();
  expect(screen.getByRole("button", { name: "Sending message" })).toBeDisabled();

  // Failed delivery: text stays, focus retained, sending state clears
  await act(async () => {
    resolveDelivery(false);
  });
  expect(agent).toHaveValue("Attempted turn");
  expect(agent).toHaveFocus();
  expect(screen.getByRole("button", { name: "Send as Agent" })).not.toBeDisabled();
});

test("survives a reply staged while an earlier turn delivery was in flight", async () => {
  let resolveDelivery!: (value: boolean) => void;
  const deliveryPromise = new Promise<boolean>((resolve) => {
    resolveDelivery = resolve;
  });
  const send = vi.fn().mockReturnValue(deliveryPromise);
  const view = render(<TurnComposers onSendTurn={send} />);
  const agent = screen.getByRole("textbox", { name: "Agent message" });
  fireEvent.change(agent, { target: { value: "First typed message" } });

  fireEvent.click(screen.getByRole("button", { name: "Send as Agent" }));
  expect(agent).toHaveValue("First typed message");

  // While in flight, a new suggestion is staged
  view.rerender(<TurnComposers onSendTurn={send} stagedReply={{ text: "Newer suggested reply", nonce: "stage-2" }} />);
  expect(agent).toHaveValue("Newer suggested reply");

  // First delivery now succeeds: it must NOT overwrite or clear the newer staged reply!
  await act(async () => {
    resolveDelivery(true);
  });
  expect(agent).toHaveValue("Newer suggested reply");
  expect(agent).toHaveFocus();
  expect(screen.getByRole("button", { name: "Send as Agent" })).not.toBeDisabled();
});
