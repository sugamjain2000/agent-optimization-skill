import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CitationSources } from "./CitationSources";
import { GuidanceCard } from "./GuidanceCard";

describe("KB-* and SOP-* knowledge badge pills", () => {
  it("extracts and renders semantic KB-* and SOP-* pills in CitationSources", () => {
    render(
      <CitationSources
        citations={[
          {
            type: "citation",
            title: "[KB-104] HSA Pharmacy Receipt Substantiation",
            uri: "https://docs.cymbal.example/kb-104",
            snippet: "Itemized pharmacy receipts must show Rx date and amount.",
          },
          {
            type: "citation",
            title: "SOP-208: Temporary Card Hold Release",
            snippet: "Release temporary holds after verifying claim receipt upload.",
          },
        ]}
      />,
    );

    expect(screen.getByText("KB-104")).toHaveAttribute("data-knowledge-badge", "KB-104");
    expect(screen.getByRole("link", { name: "HSA Pharmacy Receipt Substantiation" })).toHaveAttribute(
      "href",
      "https://docs.cymbal.example/kb-104",
    );
    expect(screen.getByText("SOP-208")).toHaveAttribute("data-knowledge-badge", "SOP-208");
    expect(screen.getByText("Temporary Card Hold Release")).toBeVisible();
  });

  it("renders KB-* and SOP-* pills in GuidanceCard sources while preserving updated ×N and feedback", () => {
    const { container } = render(
      <GuidanceCard
        updateCount={2}
        guidance={{
          id: "guid-1",
          title: "[SOP-301] Card Decline Triage",
          suggestedAction: {
            guideline: "Confirm recent pharmacy transaction and check substantiation status.",
            state: "ACTIVE",
          },
          knowledgeSources: [
            {
              title: "KB-412 — Substantiation Grace Period",
              uri: "https://docs.cymbal.example/kb-412",
              snippets: ["Members have 45 days to submit receipts."],
            },
          ],
        }}
      />,
    );

    expect(container.querySelector('[data-knowledge-badge="SOP-301"]')).toHaveTextContent("SOP-301");
    expect(container.querySelector('[data-knowledge-badge="KB-412"]')).toHaveTextContent("KB-412");
    expect(screen.getByText("Card Decline Triage")).toBeVisible();
    expect(screen.getByText("updated ×2")).toBeVisible();
  });
});
