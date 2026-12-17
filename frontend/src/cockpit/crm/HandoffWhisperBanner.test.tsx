import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HandoffWhisperBanner } from "./CrmPanelView";

describe("HandoffWhisperBanner", () => {
  it("renders nothing when handoff has neither reason nor summary", () => {
    const { container } = render(<HandoffWhisperBanner handoff={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders verified status, humanized reason, summary, and flattened extra fields", () => {
    render(
      <HandoffWhisperBanner
        handoff={{
          source: "live",
          customerName: "Dana Rowe",
          verified: true,
          reason: "card_decline_dispute",
          summary: "Caller requested specialist review for a pharmacy HSA decline.",
          details: {
            accountTier: "Gold",
            params: { claimAmount: 84.5, reason: "ignored_duplicate" },
          },
        }}
      />,
    );

    expect(screen.getByTestId("handoff-whisper-banner")).toBeInTheDocument();
    expect(screen.getByTestId("handoff-notes-verified")).toHaveTextContent("Verified");
    expect(screen.getByTestId("handoff-notes-customer")).toHaveTextContent("Dana Rowe");
    expect(screen.getByTestId("handoff-notes-reason")).toHaveTextContent(
      "Reason: Card decline dispute",
    );
    expect(screen.getByTestId("handoff-notes-summary")).toHaveTextContent(
      "Caller requested specialist review for a pharmacy HSA decline.",
    );
    expect(screen.getByTestId("handoff-notes-details")).toHaveTextContent("Account tier");
    expect(screen.getByTestId("handoff-notes-details")).toHaveTextContent("Gold");
    expect(screen.getByTestId("handoff-notes-details")).toHaveTextContent("Claim amount");
    expect(screen.getByTestId("handoff-notes-details")).toHaveTextContent("84.5");
  });
});
