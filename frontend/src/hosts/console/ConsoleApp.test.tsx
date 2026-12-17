import { HeadlessCompanionClient } from "@gecx/companion-kit";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { foldAssist } from "../../state/companionState";
import { foldChrome } from "../../state/conversationState";
import { ConsoleApp } from "./ConsoleApp";
import type { LiveConsole } from "./useLiveConsole";

vi.mock("../../api/health", () => ({
  fetchHealth: vi.fn(async () => ({ status: "ok", revision: "test-rev" })),
}));

vi.mock("../../cockpit/assist/uim/UimAssistPanel", () => ({
  UimAssistPanel: ({ conversationName, standbyConversationName, conversationProfileName, notifierToken, interactive }: {
    conversationName?: string;
    standbyConversationName?: string;
    conversationProfileName?: string;
    notifierToken?: string;
    interactive?: boolean;
  }) => <section
    aria-label="Google module test adapter"
    data-interactive={String(interactive)}
    data-conversation={conversationName ?? ""}
    data-standby={standbyConversationName ?? ""}
    data-profile={conversationProfileName ?? ""}
    data-token={notifierToken ?? ""}
  />,
}));

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

function mockNotifierToken(overrides: Record<string, unknown> = {}) {
  return vi.spyOn(window, "fetch").mockResolvedValue(new Response(JSON.stringify({
    token: "notifier-jwt",
    conversationProfile: "projects/p/locations/us/conversationProfiles/prof",
    standbyConversation: "projects/p/locations/us/conversations/standby",
    ...overrides,
  }), { status: 200, headers: { "Content-Type": "application/json" } }));
}

const client = new HeadlessCompanionClient({
  baseUrl: "/api/demo/presenter/kit",
  conversationId: "presenter-call-0001",
  transport: "sse",
});

function live(overrides: Partial<LiveConsole> = {}): LiveConsole {
  return {
    phase: "ready",
    call: null,
    chrome: foldChrome([]),
    assist: foldAssist([]),
    client,
    actions: {},
    notice: null,
    replayReady: false,
    summaryAuthority: false,
    starting: false,
    selectedModality: "chat",
    setSelectedModality: vi.fn(),
    surface: { composers: "both", transport: "browser", seating: "paired" },
    selectedTransport: "browser_microphone",
    setSelectedTransport: vi.fn(),
    telephonyAvailable: false,
    pairedAvailable: false,
    voice: {
      abandonPreparedVoice: vi.fn().mockResolvedValue(undefined),
      active: false,
      resourcesHeld: false,
      beginSpeak: vi.fn(() => false),
      endSpeak: vi.fn(),
      prepareVoice: vi.fn().mockResolvedValue(true),
      preparing: false,
      reconnectVoice: vi.fn().mockResolvedValue(undefined),
      toggleMute: vi.fn(),
      state: {
        muted: false,
        reconnecting: false,
        provisionalTranscripts: [],
        errorMessage: null,
        legs: { caller: "awaiting", agent: "awaiting" },
        needsUserGesture: false,
        needsReconnect: false,
        ready: false,
        requestedRole: null,
        speakingRole: null,
      },
    },
    voiceAvailable: true,
    retryPending: null,
    takeOver: vi.fn().mockResolvedValue(undefined),
    retryBootstrap: vi.fn().mockResolvedValue(undefined),
    authority: { controllerId: "presenter-controller", epoch: 1 },
    clearNotice: vi.fn(),
    ...overrides,
  };
}

test("switching the assist panel preserves the live seat and mounts the connector transport", async () => {
  const onStart = vi.fn();
  const onEnd = vi.fn();
  const onReset = vi.fn();
  const fetch = mockNotifierToken({ conversation: "projects/p/locations/us/conversations/demo-abc" });
  const disconnect = vi.spyOn(client, "disconnect");
  const active = live({ replayReady: true, call: { callId: "presenter-call-0001", modality: "chat",
      audioTransport: "browser_microphone", state: "active", createdAt: "2026-09-14T00:00:00Z", updatedAt: "2026-09-14T00:00:00Z", acceptedAt: "2026-09-14T00:00:00Z", activeAt: null, endedAt: null, failureCode: null }, chrome: { ...foldChrome([]), stage: "active_text", modality: "text" }, actions: { onStart, onEnd, onReset } });
  render(<ConsoleApp liveFactory={() => active} />);
  // The resolver falls back to UIM with no build table, so the module mounts
  // immediately — the test switches away and back to exercise the seam.
  const adapter = await screen.findByLabelText("Google module test adapter");
  expect(adapter).toHaveAttribute("data-token", "notifier-jwt");
  expect(adapter).toHaveAttribute("data-profile", "projects/p/locations/us/conversationProfiles/prof");
  expect(adapter).toHaveAttribute("data-conversation", "projects/p/locations/us/conversations/demo-abc");
  expect(adapter).toHaveAttribute("data-interactive", "true");
  expect(fetch).toHaveBeenCalledWith("/api/v1/uim/notifier-token", expect.objectContaining({
    method: "POST",
    body: JSON.stringify({ callId: "presenter-call-0001" }),
  }));
  const composer = screen.getByRole("textbox", { name: /agent message/i });
  fireEvent.change(composer, { target: { value: "Keep my draft" } });
  const selector = screen.getByRole("combobox", { name: "Assist view" });
  fireEvent.change(selector, { target: { value: "react" } });
  expect(screen.queryByRole("region", { name: "Google module test adapter" })).not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: /agent message/i })).toBe(composer);
  expect(composer).toHaveValue("Keep my draft");
  expect(onStart).not.toHaveBeenCalled();
  expect(onEnd).not.toHaveBeenCalled();
  expect(onReset).not.toHaveBeenCalled();
  expect(disconnect).not.toHaveBeenCalled();
});

test.each(["chat", "voice"] as const)("Replay waits for the existing %s lifecycle to end and resources to release", modality => {
  const onEnd = vi.fn();
  const active = live({ actions: { onEnd }, call: {
    callId: "presenter-call-0001", modality, audioTransport: "browser_microphone", state: "active", createdAt: "2026-08-29T15:00:00Z",
    updatedAt: "2026-08-29T15:00:00Z", acceptedAt: "2026-08-29T15:00:00Z", activeAt: null, endedAt: null, failureCode: null,
  }});
  const { rerender } = render(<ConsoleApp liveFactory={() => active} />);
  fireEvent.click(screen.getByRole("button", { name: "Companion Replay" }));
  expect(screen.getByRole("button", { name: "Companion Replay" })).toBeDisabled();
  expect(onEnd).not.toHaveBeenCalled();
  // Canceling a mode request never ends or navigates away from the active call.
  expect(screen.queryByRole("link", { name: "Companion Replay" })).not.toBeInTheDocument();
  const ended = { ...active, call: { ...active.call!, state: "complete" as const }, voice: { ...active.voice, active: true, resourcesHeld: true } };
  rerender(<ConsoleApp liveFactory={() => ended} />);
  expect(screen.getByRole("button", { name: "Companion Replay" })).toBeDisabled();
  rerender(<ConsoleApp liveFactory={() => ({ ...ended, voice: { ...ended.voice, resourcesHeld: false } })} />);
  expect(screen.getByRole("link", { name: "Companion Replay" })).toHaveAttribute("href", "/replay.html");
});

test.each(["starting", "preparing"] as const)("Replay cannot interrupt %s a live conversation", boundary => {
  const value = live();
  render(<ConsoleApp liveFactory={() => ({ ...value, starting: boundary === "starting", voice: { ...value.voice, preparing: boundary === "preparing" } })} />);
  expect(screen.getByRole("button", { name: "Companion Replay" })).toBeDisabled();
});

test("an unavailable presenter offers Replay in a separate tab without replacing its session", () => {
  render(<ConsoleApp liveFactory={() => live({ phase: "unavailable" })} />);
  expect(screen.getByRole("link", { name: "Open Companion Replay in a separate tab" })).toHaveAttribute("target", "_blank");
});

test("shows an honest protected-runtime bootstrap instead of fixture cockpit data", () => {
  render(<ConsoleApp liveFactory={() => live({ phase: "bootstrapping" })} />);
  expect(screen.getByRole("heading", { name: /connecting protected presenter/i })).toBeInTheDocument();
  expect(screen.queryByText(/no live systems connected/i)).not.toBeInTheDocument();
});

test("surfaces explicit controller takeover", () => {
  const takeOver = vi.fn().mockResolvedValue(undefined);
  render(<ConsoleApp liveFactory={() => live({
    phase: "takeover",
    notice: "Another tab controls this presenter session.",
    takeOver,
  })} />);

  fireEvent.click(screen.getByRole("button", { name: /use here instead/i }));
  expect(takeOver).toHaveBeenCalledTimes(1);
});

test("surfaces unavailable state with an explicit retry", () => {
  const retryBootstrap = vi.fn().mockResolvedValue(undefined);
  render(<ConsoleApp liveFactory={() => live({
    phase: "unavailable",
    notice: "The protected presenter runtime is unavailable.",
    retryBootstrap,
  })} />);

  expect(screen.getByRole("alert")).toHaveTextContent(/protected presenter runtime is unavailable/i);
  fireEvent.click(screen.getByRole("button", { name: /retry protected connection/i }));
  expect(retryBootstrap).toHaveBeenCalledTimes(1);
});

test("keeps the cockpit design and both chat composers while offering presenter voice", () => {
  const onSendTurn = vi.fn();
  render(<ConsoleApp liveFactory={() => live({
    call: {
      callId: "presenter-call-0001",
      modality: "chat",
      audioTransport: "browser_microphone",
      state: "active",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: "2026-08-29T15:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    chrome: {
      ...foldChrome([]),
      stage: "active_text",
      modality: "text",
    },
    actions: { onSendTurn },
    replayReady: true,
  })} />);

  expect(screen.getByRole("heading", { name: /agent assist demo console/i })).toBeInTheDocument();
  expect(screen.getByText(/standalone presenter: chat/i)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Voice" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: /caller message/i })).toBeEnabled();
  expect(screen.getByRole("textbox", { name: /agent message/i })).toBeEnabled();
  expect(screen.queryByText(/protected standalone presenter/i)).not.toBeInTheDocument();
});

test("selects text or voice before starting a protected presenter call", () => {
  const setSelectedModality = vi.fn();
  render(<ConsoleApp liveFactory={() => live({ setSelectedModality })} />);

  fireEvent.click(screen.getByRole("button", { name: "Voice" }));
  expect(setSelectedModality).toHaveBeenCalledWith("voice");
});

test("a chooser surface mounts the operator audio transport control for voice", () => {
  const setSelectedTransport = vi.fn();
  render(<ConsoleApp liveFactory={() => live({
    pairedAvailable: true,
    selectedModality: "voice",
    setSelectedTransport,
    surface: { composers: "both", seating: "paired", transport: "chooser" },
    telephonyAvailable: true,
  })} />);

  expect(screen.getByRole("group", { name: "Caller audio transport" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Phone" }));
  expect(setSelectedTransport).toHaveBeenCalledWith("twilio_phone");
});

test("a pinned-transport surface mounts no operator audio chooser", () => {
  render(<ConsoleApp liveFactory={() => live({
    selectedModality: "voice",
    surface: { composers: "both", seating: "paired", transport: "phone" },
    telephonyAvailable: true,
  })} />);

  expect(screen.getByRole("button", { name: "Voice" })).toBeEnabled();
  expect(screen.queryByRole("group", { name: "Caller audio transport" })).not.toBeInTheDocument();
});

test("a phone-transport voice call keeps composers hidden without the mic switch", () => {
  render(<ConsoleApp liveFactory={() => live({
    call: {
      callId: "presenter-call-0001",
      modality: "voice",
      audioTransport: "twilio_phone",
      state: "active",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: "2026-08-29T15:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    selectedModality: "voice",
  })} />);

  expect(screen.queryByRole("textbox", { name: /caller message/i })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: /agent message/i })).not.toBeInTheDocument();
  expect(screen.queryByRole("radio", { name: "Caller" })).not.toBeInTheDocument();
});

test("an agent-only composer surface hides the caller composer on a text call", () => {
  render(<ConsoleApp liveFactory={() => live({
    actions: { onSendTurn: vi.fn() },
    call: {
      callId: "presenter-call-0001",
      modality: "chat",
      audioTransport: "browser_microphone",
      state: "active",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: "2026-08-29T15:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    surface: { composers: "agent-only", seating: "paired", transport: "browser" },
  })} />);

  expect(screen.queryByRole("textbox", { name: /caller message/i })).not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: /agent message/i })).toBeEnabled();
});

test("a no-composer surface mounts no text composers on a text call", () => {
  render(<ConsoleApp liveFactory={() => live({
    call: {
      callId: "presenter-call-0001",
      modality: "chat",
      audioTransport: "browser_microphone",
      state: "active",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: "2026-08-29T15:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    surface: { composers: "none", seating: "paired", transport: "browser" },
  })} />);

  expect(screen.queryByRole("textbox", { name: /caller message/i })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: /agent message/i })).not.toBeInTheDocument();
});

test("freezes Start and modality while microphone permission is pending", () => {
  render(<ConsoleApp liveFactory={() => live({
    starting: true,
    voiceAvailable: true,
    voice: { ...live().voice, preparing: true },
  })} />);

  expect(screen.getByRole("button", { name: "Text" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Voice" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /start conversation/i })).toBeDisabled();
});

test("renders pre-call microphone denial as a visible alert", () => {
  render(<ConsoleApp liveFactory={() => live({
    notice: "Microphone access is required for presenter voice.",
  })} />);

  expect(screen.getByRole("alert")).toHaveTextContent(/microphone access/i);
});

test("replaces text composers with the mic-routing switch during presenter voice", () => {
  const beginSpeak = vi.fn(() => true);
  render(<ConsoleApp liveFactory={() => live({
    call: {
      callId: "presenter-call-0001",
      modality: "voice",
      audioTransport: "browser_microphone",
      state: "connecting",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: null,
      endedAt: null,
      failureCode: null,
    },
    selectedModality: "voice",
    voice: {
      ...live().voice,
      active: true,
      beginSpeak,
      state: {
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
      },
    },
  })} />);

  expect(screen.queryByRole("textbox", { name: /caller message/i })).not.toBeInTheDocument();
  const caller = screen.getByRole("radio", { name: "Caller" });
  expect(caller).toBeEnabled();
  fireEvent.click(caller);
  expect(beginSpeak).toHaveBeenCalledWith("caller");
});

test("enables voice for a restored call without posting a new lifecycle", () => {
  const onStart = vi.fn();
  const reconnectVoice = vi.fn().mockResolvedValue(undefined);
  render(<ConsoleApp liveFactory={() => live({
    actions: { onStart },
    call: {
      callId: "presenter-call-0001",
      modality: "voice",
      audioTransport: "browser_microphone",
      state: "active",
      createdAt: "2026-08-29T15:00:00Z",
      updatedAt: "2026-08-29T15:00:01Z",
      acceptedAt: "2026-08-29T15:00:00Z",
      activeAt: "2026-08-29T15:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    selectedModality: "voice",
    voice: {
      ...live().voice,
      active: true,
      reconnectVoice,
      state: {
        muted: false,
        reconnecting: false,
        provisionalTranscripts: [],
        errorMessage: null,
        legs: { caller: "awaiting", agent: "awaiting" },
        needsUserGesture: true,
        needsReconnect: true,
        ready: false,
        requestedRole: null,
        speakingRole: null,
      },
    },
  })} />);

  fireEvent.click(screen.getByRole("button", { name: "Reconnect audio" }));
  expect(reconnectVoice).toHaveBeenCalledOnce();
  expect(onStart).not.toHaveBeenCalled();
});

test("voice call controls own routing and recovery while the transcript shows both live speakers", () => {
  const current = live();
  current.call = { callId: "presenter-call-0001", modality: "voice",
      audioTransport: "browser_microphone", state: "active", createdAt: "2026-09-14T12:00:00Z", updatedAt: "2026-09-14T12:00:00Z", acceptedAt: "2026-09-14T12:00:00Z", activeAt: null, endedAt: null, failureCode: null };
  current.chrome = { ...current.chrome, stage: "active_voice", modality: "voice" };
  current.voice.active = true;
  current.voice.state.ready = true;
  current.voice.state.provisionalTranscripts = [{ messageId: "speech-one", authorRole: "end_user", text: "An unfinished request", final: false }];
  const view = render(<ConsoleApp liveFactory={() => current} />);
  expect(screen.queryByRole("button", { name: "Mute" })).not.toBeInTheDocument();
  const muted = screen.getByRole("radio", { name: "Muted" });
  expect(muted).toBeEnabled();
  expect(screen.getByText("An unfinished request")).toBeVisible();
  current.voice.state = { ...current.voice.state, muted: true, ready: false, needsReconnect: true };
  view.rerender(<ConsoleApp liveFactory={() => ({ ...current })} />);
  expect(screen.getByRole("radio", { name: "Agent" })).toBeDisabled();
  const recovery = screen.getByRole("button", { name: "Reconnect audio" });
  expect(recovery.closest('section[aria-label="Call controls"]')).not.toBeNull();
  fireEvent.click(recovery);
  expect(current.voice.reconnectVoice).toHaveBeenCalledOnce();
  current.voice.state = { ...current.voice.state, reconnecting: true };
  view.rerender(<ConsoleApp liveFactory={() => ({ ...current })} />);
  expect(screen.getByRole("button", { name: "Reconnecting…" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Enable audio" })).not.toBeInTheDocument();
});

test("post-call summary authority keeps the bound module interactive", async () => {
  const onGenerateSummary = vi.fn();
  mockNotifierToken({ conversation: "projects/p/locations/us/conversations/demo-abc" });
  const ended = live({
    replayReady: false,
    summaryAuthority: true,
    call: {
      callId: "presenter-call-0001",
      modality: "chat",
      audioTransport: "browser_microphone",
      state: "complete",
      createdAt: "2026-09-14T00:00:00Z",
      updatedAt: "2026-09-14T00:05:00Z",
      acceptedAt: "2026-09-14T00:00:00Z",
      activeAt: null,
      endedAt: "2026-09-14T00:05:00Z",
      failureCode: null,
    },
    chrome: { ...foldChrome([]), stage: "ended", modality: "text" },
    actions: { onGenerateSummary },
  });
  render(<ConsoleApp liveFactory={() => ended} />);

  const adapter = await screen.findByLabelText("Google module test adapter");
  await waitFor(() => {
    expect(adapter).toHaveAttribute("data-interactive", "true");
    expect(adapter).toHaveAttribute("data-conversation", "projects/p/locations/us/conversations/demo-abc");
  });
});

test("an unbound module mounts inert on the standby conversation", async () => {
  mockNotifierToken();
  const idle = live({
    replayReady: true,
    call: null,
    chrome: foldChrome([]),
  });
  render(<ConsoleApp liveFactory={() => idle} />);

  const adapter = await screen.findByLabelText("Google module test adapter");
  expect(adapter).toHaveAttribute("data-interactive", "false");
  expect(adapter).toHaveAttribute("data-standby", "projects/p/locations/us/conversations/standby");
  expect(adapter).toHaveAttribute("data-conversation", "");
});

test("populates PresenterVoiceComposer scripted caller turns from /api/v1/demo callerBriefs when unset on live state", async () => {
  vi.spyOn(window, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    if (url === "/api/v1/demo") {
      return Response.json({
        id: "cymbal-health",
        displayName: "Cymbal Health",
        golden: null,
        brand: { displayName: "Cymbal Health", shortName: "Cymbal", disclaimer: "" },
        customerCard: { fields: [], activity: [] },
        persona: { memberId: "CH-100", memberName: "Dana Rowe", plan: "Gold" },
        callerBriefs: [
          {
            id: "dana",
            name: "Dana Rowe",
            description: "HSA member",
            scenarios: [
              {
                id: "decline",
                title: "Pharmacy decline",
                opening: "Hi, my HSA card was declined at the pharmacy.",
                details: ["Can you check if there is a hold on my card?"],
              },
            ],
          },
        ],
        examplePrompts: [],
      });
    }
    return Response.json({
      token: "notifier-jwt",
      conversationProfile: "projects/p/locations/us/conversationProfiles/prof",
      standbyConversation: "projects/p/locations/us/conversations/standby",
      conversation: "projects/p/locations/us/conversations/demo-abc",
    });
  });

  const activeVoice = live({
    replayReady: true,
    call: {
      callId: "presenter-voice-0001",
      modality: "voice",
      audioTransport: "browser_microphone",
      state: "active",
      createdAt: "2026-09-14T00:00:00Z",
      updatedAt: "2026-09-14T00:00:00Z",
      acceptedAt: "2026-09-14T00:00:00Z",
      activeAt: "2026-09-14T00:00:01Z",
      endedAt: null,
      failureCode: null,
    },
    chrome: { ...foldChrome([]), stage: "active_voice", modality: "voice" },
    voice: {
      ...live().voice,
      active: true,
      state: {
        ...live().voice.state,
        ready: true,
        legs: { caller: "live", agent: "live" },
      },
    },
  });

  render(<ConsoleApp liveFactory={() => activeVoice} />);

  expect(await screen.findByTestId("caller-turn-badge")).toHaveTextContent("Turn 1 of 2");
  expect(screen.getByTestId("caller-turn-preview")).toHaveTextContent(
    "Hi, my HSA card was declined at the pharmacy.",
  );
});
