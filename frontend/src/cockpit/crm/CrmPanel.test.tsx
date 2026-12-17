// The CRM card's default content comes from the selected package's public
// descriptor (companion-design-library L2), never a hard-coded demo
// customer, and the `customer` prop override still wins when a host (the
// guided click-through) supplies one.
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { DemoDescriptorResponse } from "@/api/contract";

import { CrmPanel, type CustomerContext } from "./CrmPanel";
import { ScreenPopView } from "./CrmPanelView";

const PACKAGE_RESPONSE: DemoDescriptorResponse = {
  id: "cymbal-health",
  displayName: "Cymbal Health",
  brand: {
    displayName: "Cymbal Health",
    shortName: "Cymbal Health",
    disclaimer: "Synthetic demonstration data — no live systems connected.",
  },
  customerCard: {
    fields: [
      { label: "Member", value: "Riley Okafor" },
      { label: "Member ID", value: "CH-40218" },
      { label: "Plan", value: "Choice Plus HDHP with HSA" },
      { label: "Card", value: "•••• 4417" },
    ],
    activity: [
      "Rejected receipt — claim C-1042",
      "Card decline at pharmacy terminal",
      "Question about pending deposit",
    ],
  },
  examplePrompts: [
    "What does this member need to submit to lift the card suspension?",
    "Is the claim on file still missing documentation?",
    "Which balance is available for this purchase right now?",
  ],
  callerBriefs: [],
  golden: "declined-card.json",
  persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
};

function mockPackageFetch(response: DemoDescriptorResponse = PACKAGE_RESPONSE): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(response) }),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("renders the selected package's customer card, not a hard-coded demo customer", async () => {
  mockPackageFetch();
  render(<CrmPanel active />);

  await screen.findByText("Riley Okafor");
  expect(screen.getByText("CH-40218")).toBeVisible();
  expect(screen.getByText("Choice Plus HDHP with HSA")).toBeVisible();
  expect(screen.getByText("•••• 4417")).toBeVisible();
  expect(screen.getByText("Rejected receipt — claim C-1042")).toBeVisible();
  expect(screen.getByText("Card decline at pharmacy terminal")).toBeVisible();
  expect(screen.getByText("Question about pending deposit")).toBeVisible();

  expect(screen.queryByText("Jordan Sample")).not.toBeInTheDocument();
  expect(screen.queryByText("M-0000")).not.toBeInTheDocument();
});

test("shows a neutral placeholder, never stale demo copy, before the package loads", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {}))); // never resolves
  render(<CrmPanel active />);

  expect(screen.queryByText("Jordan Sample")).not.toBeInTheDocument();
  expect(screen.queryByText("Riley Okafor")).not.toBeInTheDocument();
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
});

test("a customer prop override always wins over the package descriptor", async () => {
  mockPackageFetch();
  const override: CustomerContext = {
    fields: [{ label: "Member", value: "Recorded Persona" }],
    activity: ["Recorded activity row"],
  };
  render(<CrmPanel active customer={override} />);

  await waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(screen.getByText("Recorded Persona")).toBeVisible();
  expect(screen.getByText("Recorded activity row")).toBeVisible();
  expect(screen.queryByText("Riley Okafor")).not.toBeInTheDocument();
});

test("inactive state shows the empty state, never any customer content", () => {
  mockPackageFetch();
  render(<CrmPanel active={false} />);

  expect(screen.getByText("No customer loaded")).toBeVisible();
  expect(screen.queryByText("Riley Okafor")).not.toBeInTheDocument();
});

test("ScreenPopView renders neutral em-dash placeholders when profile fields are absent and never leaks developer PII", () => {
  const { container } = render(
    <ScreenPopView
      active
      customer={{
        fields: [{ label: "Member", value: "Riley Okafor" }],
        activity: [],
      }}
    />,
  );

  expect(screen.getByText("Riley Okafor")).toBeVisible();
  expect(screen.getAllByText("—")).toHaveLength(3);
  expect(Array.from(container.querySelectorAll("dd"), (el) => el.textContent)).toEqual([
    "Riley Okafor",
    "—",
    "—",
    "—",
  ]);
  expect(container.textContent).not.toMatch(/@|DEMO-001|\d{10}/i);
});
