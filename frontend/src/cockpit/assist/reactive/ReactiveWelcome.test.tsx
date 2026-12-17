// The welcome tiles' titles/subtitles are generic module headings; the
// text a click actually sends comes from the selected package's
// `examplePrompts` (companion-design-library L2).
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { DemoDescriptorResponse } from "@/api/contract";

const appendMock = vi.fn();

vi.mock("@assistant-ui/react", () => ({
  useAui: () => ({ thread: { append: appendMock } }),
}));

// Imported after the mock above (vitest hoists `vi.mock` calls to the top
// of the module) so this resolves the mocked `useAui`.
const { ReactiveWelcome } = await import("./ReactiveWelcome");

const EXAMPLE_PROMPTS = [
  "What does this member need to submit to lift the card suspension?",
  "Is the claim on file still missing documentation?",
  "Which balance is available for this purchase right now?",
] as const;

const PACKAGE_RESPONSE: DemoDescriptorResponse = {
  id: "cymbal-health",
  displayName: "Cymbal Health",
  brand: {
    displayName: "Cymbal Health",
    shortName: "Cymbal Health",
    disclaimer: "Synthetic demonstration data — no live systems connected.",
  },
  customerCard: { fields: [{ label: "Member", value: "Riley Okafor" }], activity: [] },
  examplePrompts: [...EXAMPLE_PROMPTS],
  callerBriefs: [],
  golden: "declined-card.json",
  persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
};

afterEach(() => {
  vi.unstubAllGlobals();
  appendMock.mockClear();
});

test("tile titles and subtitles stay the generic module headings", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  render(<ReactiveWelcome />);

  expect(screen.getByText("Ask about the conversation")).toBeVisible();
  expect(screen.getByText("Use the live human transcript")).toBeVisible();
  expect(screen.getByText("Search the knowledge base")).toBeVisible();
  expect(screen.getByText("Find a tool or workflow")).toBeVisible();
});

test("clicking a tile sends the package's example prompt at that position", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(PACKAGE_RESPONSE) }),
  );
  render(<ReactiveWelcome />);
  const button = screen.getByText("Ask about the conversation").closest("button")!;

  await waitFor(() => {
    fireEvent.click(button);
    expect(appendMock).toHaveBeenCalledWith({
      role: "user",
      content: [{ type: "text", text: EXAMPLE_PROMPTS[0] }],
    });
  });
});

test("falls back to the tile heading before the package loads", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  render(<ReactiveWelcome />);
  const button = screen.getByText("Search the knowledge base").closest("button")!;

  fireEvent.click(button);

  expect(appendMock).toHaveBeenCalledWith({
    role: "user",
    content: [{ type: "text", text: "Search the knowledge base" }],
  });
});
