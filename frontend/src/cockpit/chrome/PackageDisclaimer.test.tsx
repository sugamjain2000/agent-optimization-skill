import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { DemoDisclaimer } from "./DemoDisclaimer";

afterEach(() => {
  vi.unstubAllGlobals();
});

function stubPackage(disclaimer: string) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(
        JSON.stringify({
          id: "cymbal-health",
          displayName: "Cymbal Health",
          brand: { displayName: "Cymbal Health", shortName: "Cymbal Health", disclaimer },
          customerCard: { fields: [], activity: [] },
          examplePrompts: ["a", "b", "c"],
          golden: "declined-card.json",
          persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    ),
  );
}

test("the footer renders the package brand's disclaimer once it loads", async () => {
  stubPackage("Demonstration environment.");
  render(<DemoDisclaimer />);
  await waitFor(() => expect(screen.getByTestId("package-disclaimer")).toHaveTextContent("Demonstration environment."));
});

test("an empty disclaimer renders nothing rather than fallback copy", async () => {
  stubPackage("");
  const { container } = render(<DemoDisclaimer />);
  await new Promise(resolve => setTimeout(resolve, 20));
  expect(container).toBeEmptyDOMElement();
  expect(screen.queryByText(/synthetic/i)).not.toBeInTheDocument();
});
