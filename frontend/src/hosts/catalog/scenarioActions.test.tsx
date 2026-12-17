// M4 acceptance: catalog interactions drive kit client calls through a
// mock-transport HeadlessCompanionClient — feedback, gate decisions,
// variable capture, and private text questions.
import type { HeadlessCompanionClient } from "@gecx/companion-kit";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { AssistPanel } from "../../cockpit/assist/AssistPanel";
import { CockpitGrid } from "../../cockpit/CockpitGrid";
import { fixtureScenarios, samplesByType } from "../../fixtures/events";
import { foldChrome } from "../../state/conversationState";
import { useScenarioClient } from "./useScenarioClient";

const scenario = [
  ...fixtureScenarios.workflowAndGates,
  { ...samplesByType.proactive_guidance, sequence: 90, eventId: "evt_g90" },
];

let currentClient: HeadlessCompanionClient;

function Harness() {
  const chrome = foldChrome(scenario);
  const { client, assist, actions } = useScenarioClient(scenario);
  currentClient = client;
  return (
    <CockpitGrid
      chrome={chrome}
      assist={assist}
      client={client}
      actions={actions}
      assistPanel={
        <AssistPanel
          assist={assist}
          onAsk={actions.onAsk}
          feedActions={actions}
          onGenerateSummary={actions.onGenerateSummary}
        />
      }
    />
  );
}

function clientSpies() {
  return {
    confirmGate: vi.spyOn(currentClient, "confirmGate").mockResolvedValue(undefined),
    submitFeedback: vi.spyOn(currentClient, "submitFeedback").mockResolvedValue(undefined),
  };
}

test.each([["Approve", true], ["Reject", false]] as const)("%s submits its gate decision", (label, approved) => {
  render(<Harness />);
  const spies = clientSpies();
  fireEvent.click(screen.getByRole("button", { name: label }));
  expect(spies.confirmGate).toHaveBeenCalledWith("gate_docs_1", approved, undefined);
});

test("thumbs feedback maps to the kit vocabulary with the guidance id", () => {
  render(<Harness />);
  const spies = clientSpies();
  fireEvent.click(screen.getByRole("button", { name: "Good suggestion" }));
  expect(spies.submitFeedback).toHaveBeenCalledWith("gid_declined_card", "HELPFUL", undefined);
});

test("thumbs-down reason chips carry the kit reason code", () => {
  render(<Harness />);
  const spies = clientSpies();
  fireEvent.click(screen.getByRole("button", { name: "Rate down" }));
  fireEvent.click(screen.getByRole("button", { name: "Not useful" }));
  expect(spies.submitFeedback).toHaveBeenCalledWith(
    "gid_declined_card",
    "UNHELPFUL",
    "IRRELEVANT",
  );
});

test("the text composer sends a private question through the kit", async () => {
  render(<Harness />);
  const ask = vi.spyOn(currentClient, "ask").mockResolvedValue(undefined);
  fireEvent.change(screen.getByRole("textbox", { name: "Message your Companion" }), { target: { value: "Find the return policy" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(ask).toHaveBeenCalledWith("Find the return policy"));
  expect(screen.queryByRole("button", { name: "Start voice input" })).not.toBeInTheDocument();
});
