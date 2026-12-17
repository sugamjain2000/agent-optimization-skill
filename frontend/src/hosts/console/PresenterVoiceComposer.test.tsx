import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PresenterVoiceViewState } from "../../media/usePresenterVoiceCall";
import { PresenterVoiceComposer } from "./PresenterVoiceComposer";

function makeVoiceState(overrides: Partial<PresenterVoiceViewState> = {}): PresenterVoiceViewState {
  return {
    muted: false,
    reconnecting: false,
    provisionalTranscripts: [],
    errorMessage: null,
    legs: { caller: "live", agent: "live" },
    needsUserGesture: false,
    needsReconnect: false,
    ready: true,
    requestedRole: null,
    speakingRole: null,
    ...overrides,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PresenterVoiceComposer", () => {
  it("opens the 2-Mic keyboard shortcut popover and routes via ArrowLeft / ArrowRight", () => {
    const beginSpeak = vi.fn(() => true);
    const endSpeak = vi.fn();

    render(
      <PresenterVoiceComposer
        beginSpeak={beginSpeak}
        endSpeak={endSpeak}
        ready
        state={makeVoiceState({ speakingRole: "agent" })}
      />,
    );

    const infoButton = screen.getByTestId("dual-mic-shortcuts-info");
    fireEvent.click(infoButton);
    expect(screen.getByTestId("dual-mic-shortcuts-popover")).toHaveTextContent(
      "2-Mic Keyboard Shortcuts",
    );

    // Ensure focus leaves the button before testing window-level arrow routing.
    infoButton.blur();
    fireEvent.keyDown(window, { code: "ArrowLeft", key: "ArrowLeft" });
    expect(endSpeak).toHaveBeenCalledWith("agent");
    expect(beginSpeak).toHaveBeenCalledWith("caller");
  });

  it("plays scripted caller turns via TTS, mutes active presenter mic beforehand, and auto-switches to Agent afterwards", async () => {
    const beginSpeak = vi.fn(() => true);
    const endSpeak = vi.fn();

    vi.spyOn(window, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ audioBase64: "", durationMs: 0 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    render(
      <PresenterVoiceComposer
        beginSpeak={beginSpeak}
        endSpeak={endSpeak}
        ready
        state={makeVoiceState({ speakingRole: "caller" })}
        callId="presenter-call-1"
        authority={{ controllerId: "ctrl-1", epoch: 2, scheme: "presenter" }}
        callerTurns={[
          "Hi, my HSA card was declined at the pharmacy.",
          "Can you check why it was blocked?",
        ]}
      />,
    );

    expect(screen.getByTestId("caller-turn-badge")).toHaveTextContent("Turn 1 of 2");
    expect(screen.getByTestId("caller-turn-preview")).toHaveTextContent(
      "Hi, my HSA card was declined at the pharmacy.",
    );

    await act(async () => {
      fireEvent.click(screen.getByTestId("play-caller-turn-btn"));
    });

    await waitFor(() => {
      expect(endSpeak).toHaveBeenCalledWith("caller");
      expect(beginSpeak).toHaveBeenCalledWith("agent");
    });
    expect(screen.getByTestId("caller-turn-badge")).toHaveTextContent("Turn 2 of 2");
  });
});
