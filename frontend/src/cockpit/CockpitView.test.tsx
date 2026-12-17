import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { foldAssist } from "@/state/companionState";
import { foldChrome } from "@/state/conversationState";
import { CockpitView } from "./CockpitView";
import { ReplayAssistPanel } from "./assist/ReplayAssistPanel";
import { DisclaimerView } from "./chrome/DisclaimerView";

afterEach(() => vi.unstubAllGlobals());

test("renders explicit cockpit slots and recorded assistance without package fetch or CompanionProvider", () => {
  const fetch = vi.fn(() => { throw new Error("Replay must not fetch"); });
  vi.stubGlobal("fetch", fetch);
  const onReset = vi.fn();
  const assist = foldAssist([]);
  render(<CockpitView
    assist={assist}
    chrome={foldChrome([])}
    customer={{ fields: [{ label: "Customer", value: "Recorded customer" }], activity: ["Recorded activity"] }}
    customerVisible
    header={<header>Host header</header>}
    controls={<button onClick={onReset}>Reset story</button>}
    footer={<DisclaimerView disclaimer="Recorded demonstration" />}
    transcriptComposer={<div>Host transcript composer</div>}
    contextPanel={<section>CXAS conversation context</section>}
    assistPanel={<ReplayAssistPanel assist={assist} />}
    readOnly
  />);
  for (const text of ["Host header", "Recorded customer", "Recorded activity", "Recorded demonstration", "Host transcript composer", "CXAS conversation context"]) {
    expect(screen.getByText(text)).toBeVisible();
  }
  expect(screen.getByRole("textbox", { name: "Message your Companion" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Reset story" }));
  expect(onReset).toHaveBeenCalledOnce();
  expect(fetch).not.toHaveBeenCalled();
});

test("checkpoint target changes select the corresponding tab while manual inspection remains possible", () => {
  const assist = { ...foldAssist([]), summary: { situation: "Recorded summary" } };
  const props = {
    assist, chrome: foldChrome([]), customer: { fields: [], activity: [] }, customerVisible: true,
    assistPanel: <ReplayAssistPanel assist={assist} />, readOnly: true,
  };
  const { rerender } = render(<CockpitView {...props} demoTarget={{ surface: "reactive", entityId: "question-1" }} />);
  fireEvent.click(screen.getByRole("tab", { name: "Tool history" }));
  expect(screen.getByRole("tab", { name: "Tool history" })).toHaveAttribute("aria-selected", "true");
  rerender(<CockpitView {...props} demoTarget={{ surface: "summary" }} />);
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText("Recorded summary")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Tool history" }));
  rerender(<CockpitView {...props} demoTarget={{ surface: "summary" }} />);
  expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
  rerender(<CockpitView {...props} demoTarget={{ surface: "reactive", entityId: "question-2" }} />);
  expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");
});

test("recorded approval exposes only the scripted Approve action", () => {
  const assist = foldAssist([]);
  assist.pendingGates = { "execution-1": {
    id: "gate-1", gateId: "gate-1", executionId: "execution-1",
    timestamp: "2026-09-07T00:00:00Z", status: "PENDING", actionDescription: "Recorded action",
  } };
  const onApprove = vi.fn();
  render(<ReplayAssistPanel assist={assist} approvableExecutionIds={["execution-1"]} onApprove={onApprove} />);
  expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect(onApprove).toHaveBeenCalledExactlyOnceWith("execution-1");
});

test("an ineligible pending execution stays disabled beside an eligible recorded approval", () => {
  const assist = foldAssist([]);
  assist.pendingGates = Object.fromEntries(["eligible", "unsupported"].map(executionId => [executionId, {
    id: executionId, gateId: executionId, executionId, timestamp: "2026-09-07T00:00:00Z", status: "PENDING" as const, actionDescription: executionId,
  }]));
  const onApprove = vi.fn();
  render(<ReplayAssistPanel assist={assist} approvableExecutionIds={["eligible"]} onApprove={onApprove} />);
  const cards = screen.getAllByRole("article");
  expect(within(cards[0]!).getByRole("button", { name: "Approve" })).toBeEnabled();
  expect(within(cards[1]!).getByRole("button", { name: "Approve" })).toBeDisabled();
  fireEvent.click(within(cards[1]!).getByRole("button", { name: "Approve" }));
  expect(onApprove).not.toHaveBeenCalled();
});

test("an assistance render failure leaves call controls and transcript usable and can recover", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  let fails = true;
  function BrokenAssist() {
    if (fails) throw new Error("private diagnostic detail");
    return <p>Assistance restored</p>;
  }
  const end = vi.fn();
  render(<CockpitView assist={foldAssist([])} chrome={foldChrome([])}
    customer={{ fields: [], activity: [] }} customerVisible
    controls={<button onClick={end}>End conversation</button>}
    transcriptComposer={<input aria-label="Human draft" />}
    assistPanel={<BrokenAssist />} />);
  expect(screen.getByRole("alert")).toHaveTextContent("Assistance could not be displayed");
  expect(screen.queryByText("private diagnostic detail")).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Human draft" }), { target: { value: "Keep working" } });
  fireEvent.click(screen.getByRole("button", { name: "End conversation" }));
  expect(end).toHaveBeenCalledOnce();
  fails = false;
  fireEvent.click(screen.getByRole("button", { name: "Retry assistance" }));
  expect(screen.getByText("Assistance restored")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Human draft" })).toHaveValue("Keep working");
  log.mockRestore();
});
