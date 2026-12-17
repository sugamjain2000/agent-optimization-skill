import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CueServiceWatermark, type CueServiceState } from "./CueServiceWatermark";

const MOCK_STATE: CueServiceState = {
  enabled: false,
  activeBundleId: "cymbal-voice-pilot",
  availableBundles: [
    {
      bundleId: "cymbal-voice-pilot",
      displayName: "Cymbal Health — Card Decline & Replacement",
      description: "4-step storyboard",
      ruleCount: 4,
    },
    {
      bundleId: "claims-substantiation",
      displayName: "Cymbal Health — Claims & Substantiation",
      description: "2-step storyboard",
      ruleCount: 2,
    },
  ],
  activeRules: [
    {
      id: "step_1_decline_triage",
      label: "Decline Triage",
      word: "pharmacy",
      speaker: "caller",
      afterRuleId: null,
      fired: false,
    },
    {
      id: "step_2_substantiation_check",
      label: "Substantiation Check",
      word: "prescription",
      speaker: "caller",
      afterRuleId: "step_1_decline_triage",
      fired: false,
    },
  ],
  firedRuleIds: [],
};

describe("CueServiceWatermark", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.history.replaceState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("stays hidden by default on audience surfaces and reveals on Ctrl+Shift+K", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => MOCK_STATE,
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<CueServiceWatermark callId="call-123" />);
    expect(screen.queryByTestId("cue-service-watermark")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: "K", ctrlKey: true, shiftKey: true });

    await waitFor(() => {
      expect(screen.getByTestId("cue-service-watermark")).toBeInTheDocument();
    });
    expect(screen.getByText(/cueService =/)).toHaveTextContent("cueService = OFF");
  });

  it("opens automatically when ?presenter=1 is present and toggles ON/OFF on click", async () => {
    window.history.replaceState({}, "", "/?presenter=1");
    const fetchMock = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) => {
      if (init?.method === "PUT") {
        return {
          ok: true,
          json: async () => ({ ...MOCK_STATE, enabled: true }),
        };
      }
      return {
        ok: true,
        json: async () => MOCK_STATE,
      };
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<CueServiceWatermark callId="call-123" />);

    await waitFor(() => {
      expect(screen.getByTestId("cue-service-watermark")).toBeInTheDocument();
    });

    expect(screen.getByText(/cueService =/)).toHaveTextContent("cueService = OFF");
    expect(screen.getByText("[cymbal-voice-pilot]")).toBeInTheDocument();

    fireEvent.click(screen.getByText(/cueService =/));

    await waitFor(() => {
      expect(screen.getByText(/cueService =/)).toHaveTextContent("cueService = ON");
    });
  });

  it("opens quick-pick popover when clicking bundle name and offers pop-out when Document PiP exists", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => MOCK_STATE,
      }),
    );
    const requestWindow = vi.fn().mockResolvedValue({
      document: document.implementation.createHTMLDocument("pip"),
      addEventListener: vi.fn(),
      close: vi.fn(),
    });
    Object.defineProperty(window, "documentPictureInPicture", {
      configurable: true,
      value: { requestWindow },
    });

    render(<CueServiceWatermark defaultOpen />);

    await waitFor(() => {
      expect(screen.getByText("[cymbal-voice-pilot]")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("[cymbal-voice-pilot]"));

    expect(screen.getByRole("dialog", { name: /cueService quick pick/i })).toBeInTheDocument();
    expect(screen.getByText("pharmacy")).toBeInTheDocument();
    expect(screen.getByText("prescription")).toBeInTheDocument();
    expect(screen.getByTestId("cue-service-popout")).toBeInTheDocument();
  });
});
