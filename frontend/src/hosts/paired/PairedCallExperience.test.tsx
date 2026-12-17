import { HeadlessCompanionClient, type ClientTransportConfig } from "@gecx/companion-kit";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { RoomPreview } from "./RoomPreview";
import type { CallResponse, RoomAccessClient } from "./roomApi";

const mediaFakes = vi.hoisted(() => ({
  disposePrepared: vi.fn(),
  hookCalls: [] as Array<Record<string, unknown>>,
  preflight: vi.fn(),
  provisionalTranscripts: [] as Array<Record<string, unknown>>,
  retainPrepared: vi.fn(),
}));

vi.mock("../../media/VoiceMediaResources", () => ({
  preflightVoiceMedia: (...args: unknown[]) => mediaFakes.preflight(...args),
}));

vi.mock("../../media/preparedMedia", () => ({
  disposePreparedVoiceMedia: (...args: unknown[]) => mediaFakes.disposePrepared(...args),
  retainPreparedVoiceMedia: (...args: unknown[]) => mediaFakes.retainPrepared(...args),
}));

vi.mock("../../media/useVoiceCall", () => ({
  useVoiceCall: (options: Record<string, unknown>) => {
    mediaFakes.hookCalls.push(options);
    return {
      active: options.call !== null && options.call !== undefined,
      enableAudio: vi.fn(),
      reconnectAudio: vi.fn(),
      state: {
        degradedMessage: null,
        errorMessage: null,
        localConnection: "connecting",
        muted: false,
        needsReconnect: false,
        peerConnection: "awaiting",
        peerMuted: false,
        playbackBlocked: false,
        provisionalTranscripts: mediaFakes.provisionalTranscripts,
      },
      toggleMute: vi.fn(),
    };
  },
}));

beforeEach(() => {
  mediaFakes.disposePrepared.mockReset().mockResolvedValue(undefined);
  mediaFakes.hookCalls.length = 0;
  mediaFakes.preflight.mockReset();
  mediaFakes.provisionalTranscripts.length = 0;
  mediaFakes.retainPrepared.mockReset().mockResolvedValue(undefined);
  // These tests exercise the React assistance surfaces; pin a react-marked
  // build so the resolver does not mount the Google module transport.
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "custom", allow_switch: true });
  window.localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const publicAccess = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  runtimeRevision: 1,
  callerStatus: { occupancy: "claimed", tabState: "active", releaseAt: null },
  agentStatus: { occupancy: "claimed", tabState: "active", releaseAt: null },
} as const;

const offering: CallResponse = {
  callId: "call_12345678",
  modality: "chat",
  state: "offering",
  offerExpiresAt: "2026-08-29T12:00:30Z",
  createdAt: "2026-08-29T12:00:00Z",
  updatedAt: "2026-08-29T12:00:00Z",
  acceptedAt: null,
  activeAt: null,
  endedAt: null,
  failureCode: null,
};

const active: CallResponse = {
  ...offering,
  state: "active",
  acceptedAt: "2026-08-29T12:00:03Z",
  activeAt: "2026-08-29T12:00:05Z",
  updatedAt: "2026-08-29T12:00:05Z",
};

const voiceOffering: CallResponse = {
  ...offering,
  modality: "voice",
};

const voiceConnecting: CallResponse = {
  ...voiceOffering,
  acceptedAt: "2026-08-29T12:00:03Z",
  state: "connecting",
  updatedAt: "2026-08-29T12:00:03Z",
};

function session(role: "caller" | "agent", callId: string | null = null, epoch = 2) {
  return {
    tenantSlug: "demo-tenant",
    role,
    instance: { slug: "demo-room", generation: 1, callerClaimed: true, agentClaimed: true },
    state: "active" as const,
    runtimeRevision: 1,
    activeCallId: callId,
    controller: { controlledByThisTab: true, epoch, leaseExpiresAt: "2026-08-29T12:00:30Z" },
  };
}

function client(role: "caller" | "agent", overrides: Partial<RoomAccessClient> = {}): RoomAccessClient {
  return {
    controllerId: "tab_controller_1234",
    getPublicAccess: vi.fn().mockResolvedValue(publicAccess),
    getCurrentSession: vi.fn().mockResolvedValue(session(role)),
    recoverSession: vi.fn(),
    join: vi.fn(),
    claimController: vi.fn().mockResolvedValue({ epoch: 2, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    releaseController: vi.fn().mockResolvedValue({ epoch: 3, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    leaveSession: vi.fn().mockResolvedValue(undefined),
    setPresence: vi.fn(),
    heartbeatPresence: vi.fn(),
    getCurrentOffer: vi.fn().mockResolvedValue(null),
    startCall: vi.fn(),
    acceptCall: vi.fn(),
    declineCall: vi.fn(),
    endCall: vi.fn(),
    resetCall: vi.fn(),
    getCall: vi.fn(),
    getEvents: vi.fn().mockResolvedValue({
      conversationId: active.callId,
      events: [],
      latestSequence: 0,
      nextSequence: 0,
      replayComplete: true,
    }),
    sendMessage: vi.fn(),
    ...overrides,
  };
}

function mockKitFactory(created: HeadlessCompanionClient[] = []) {
  return (config: ClientTransportConfig) => {
    const kit = new HeadlessCompanionClient({ ...config, transport: "mock" });
    created.push(kit);
    return kit;
  };
}

test("Caller starts a text offer, then gets only the minimal transcript and Caller composer", async () => {
  const startCall = vi.fn().mockResolvedValueOnce(offering).mockResolvedValueOnce(offering);
  const room = client("caller", { startCall });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  expect(await screen.findByRole("button", { name: "Start text call" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Start text call" }));
  expect(await screen.findByText("Waiting for the Agent to accept")).toBeVisible();
  expect(startCall).toHaveBeenCalledWith("chat", { controllerId: room.controllerId, epoch: 2 }, expect.stringMatching(/^start_/));

  expect(screen.queryByText("Agent Assist")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Agent message")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /voice/i })).not.toBeInTheDocument();
  expect(screen.getByText("Web chat ready")).toBeVisible();
  expect(screen.queryByText("Voice unavailable")).not.toBeInTheDocument();
});

test("Agent discovers and accepts the server-reserved offer, then sees one Agent composer in the existing cockpit", async () => {
  const room = client("agent", {
    getCurrentOffer: vi.fn().mockResolvedValue(offering),
    acceptCall: vi.fn().mockResolvedValue(active),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  expect(await screen.findByRole("heading", { name: "Incoming chat call" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Accept call" }));

  expect(await screen.findByRole("heading", { name: "Agent Assist Demo Console" })).toBeVisible();
  expect(screen.getByLabelText("Agent message")).toBeEnabled();
  expect(screen.queryByLabelText("Caller message")).not.toBeInTheDocument();
  expect(screen.getByText("Human conversation")).toBeVisible();
  expect(room.acceptCall).toHaveBeenCalledWith("call_12345678", { controllerId: room.controllerId, epoch: 2 }, expect.stringMatching(/^accept_/));
});

test.each(["caller", "agent"] as const)(
  "%s mounts signed voice media while the accepted server call is connecting",
  async role => {
    const room = client(role, {
      getCurrentSession: vi.fn().mockResolvedValue(session(role, voiceConnecting.callId)),
      getCall: vi.fn().mockResolvedValue(voiceConnecting),
    });
    render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

    if (role === "agent") {
      expect(await screen.findByRole("heading", { name: "Agent Assist Demo Console" })).toBeVisible();
      expect(screen.queryByLabelText("Agent message")).not.toBeInTheDocument();
      expect(screen.getByText("Local Audio").parentElement).toHaveTextContent("connecting");
      expect(screen.getByText("Peer Audio").parentElement).toHaveTextContent("awaiting");
    } else {
      expect(await screen.findByRole("heading", { name: "Caller conversation" })).toBeVisible();
      expect(screen.queryByLabelText("Caller message")).not.toBeInTheDocument();
      expect(screen.getByText("Voice connecting")).toBeVisible();
    }

    await waitFor(() => expect(mediaFakes.hookCalls.some(call => call.replayReady === true)).toBe(true));
    expect(mediaFakes.hookCalls.some(call => call.replayReady === false)).toBe(true);
    expect(mediaFakes.hookCalls.at(-1)).toMatchObject({
      call: voiceConnecting,
      role,
    });
  },
);

test.each(["caller", "agent"] as const)(
  "%s sees both speakers' live interim voice transcript rows",
  async role => {
    mediaFakes.provisionalTranscripts.push(
      { authorRole: "end_user", final: false, messageId: "caller-live", text: "Caller is speaking live" },
      { authorRole: "human_agent", final: true, messageId: "agent-live", text: "Agent already said this" },
    );
    const room = client(role, {
      getCurrentSession: vi.fn().mockResolvedValue(session(role, voiceConnecting.callId)),
      getCall: vi.fn().mockResolvedValue(voiceConnecting),
    });
    render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

    expect(await screen.findByText("Caller is speaking live")).toBeVisible();
    expect(screen.getByText("Agent already said this")).toBeVisible();
  },
);

test("Caller voice start hands user-gesture media to the exact returned call before rendering it", async () => {
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const startCall = vi.fn().mockResolvedValue(voiceOffering);
  const room = client("caller", { startCall });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Start voice call" }));

  await waitFor(() => expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(
    voiceOffering.callId,
    "caller",
    resources,
  ));
  expect(mediaFakes.preflight.mock.invocationCallOrder[0]).toBeLessThan(
    startCall.mock.invocationCallOrder[0]!,
  );
  expect(screen.getByText("Waiting for the Agent to accept")).toBeVisible();
});

test("Agent voice accept prepares media from the click and retains it for the exact connecting call", async () => {
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const acceptCall = vi.fn().mockResolvedValue(voiceConnecting);
  const room = client("agent", {
    acceptCall,
    getCurrentOffer: vi.fn().mockResolvedValue(voiceOffering),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Accept call" }));

  await waitFor(() => expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(
    voiceConnecting.callId,
    "agent",
    resources,
  ));
  expect(mediaFakes.preflight.mock.invocationCallOrder[0]).toBeLessThan(
    acceptCall.mock.invocationCallOrder[0]!,
  );
  expect(await screen.findByRole("heading", { name: "Agent Assist Demo Console" })).toBeVisible();
});

test("ambiguous voice start reuses both mutation identity and prepared media until exact success", async () => {
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const startCall = vi.fn()
    .mockRejectedValueOnce({ status: 503, code: "CALL_OUTCOME_UNKNOWN", message: "Call start is being reconciled." })
    .mockResolvedValueOnce(voiceOffering);
  const room = client("caller", { startCall });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  const start = await screen.findByRole("button", { name: "Start voice call" });

  fireEvent.click(start);
  expect(await screen.findByRole("alert")).toHaveTextContent("Call start is being reconciled.");
  fireEvent.click(screen.getByRole("button", { name: "Start voice call" }));

  await waitFor(() => expect(startCall).toHaveBeenCalledTimes(2));
  expect(startCall.mock.calls[1]?.[2]).toBe(startCall.mock.calls[0]?.[2]);
  expect(mediaFakes.preflight).toHaveBeenCalledOnce();
  expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(voiceOffering.callId, "caller", resources);
  expect(resources.close).not.toHaveBeenCalled();
});

test("ambiguous voice accept reuses the offer mutation and prepared media until exact success", async () => {
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const acceptCall = vi.fn()
    .mockRejectedValueOnce({ status: 503, code: "CALL_OUTCOME_UNKNOWN", message: "Call accept is being reconciled." })
    .mockResolvedValueOnce(voiceConnecting);
  const room = client("agent", {
    acceptCall,
    getCurrentOffer: vi.fn().mockResolvedValue(voiceOffering),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Accept call" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Call accept is being reconciled.");
  fireEvent.click(screen.getByRole("button", { name: "Accept call" }));

  await waitFor(() => expect(acceptCall).toHaveBeenCalledTimes(2));
  expect(acceptCall.mock.calls[1]?.[2]).toBe(acceptCall.mock.calls[0]?.[2]);
  expect(mediaFakes.preflight).toHaveBeenCalledOnce();
  expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(voiceConnecting.callId, "agent", resources);
  expect(resources.close).not.toHaveBeenCalled();
});

test("Caller poll reconciliation transfers ambiguous start media to the exact server call", async () => {
  vi.useFakeTimers();
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const room = client("caller", {
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("caller"))
      .mockResolvedValue(session("caller", voiceConnecting.callId)),
    getCall: vi.fn().mockResolvedValue(voiceConnecting),
    startCall: vi.fn().mockRejectedValue({
      status: 503,
      code: "CALL_OUTCOME_UNKNOWN",
      message: "Call start is being reconciled.",
    }),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });

  fireEvent.click(screen.getByRole("button", { name: "Start voice call" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("alert")).toHaveTextContent("Call start is being reconciled.");
  await act(async () => vi.advanceTimersByTimeAsync(2_000));

  expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(
    voiceConnecting.callId,
    "caller",
    resources,
  );
  expect(resources.close).not.toHaveBeenCalled();
  expect(mediaFakes.hookCalls.at(-1)).toMatchObject({ call: voiceConnecting, role: "caller" });
});

test("Agent poll reconciliation transfers ambiguous accept media to the matching call", async () => {
  vi.useFakeTimers();
  const resources = { close: vi.fn(), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const room = client("agent", {
    acceptCall: vi.fn().mockRejectedValue({
      status: 503,
      code: "CALL_OUTCOME_UNKNOWN",
      message: "Call accept is being reconciled.",
    }),
    getCurrentOffer: vi.fn().mockResolvedValue(voiceOffering),
    getCall: vi.fn().mockResolvedValue(voiceConnecting),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });

  fireEvent.click(screen.getByRole("button", { name: "Accept call" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("alert")).toHaveTextContent("Call accept is being reconciled.");
  await act(async () => vi.advanceTimersByTimeAsync(2_000));

  expect(mediaFakes.retainPrepared).toHaveBeenCalledWith(
    voiceConnecting.callId,
    "agent",
    resources,
  );
  expect(resources.close).not.toHaveBeenCalled();
  expect(mediaFakes.hookCalls.at(-1)).toMatchObject({ call: voiceConnecting, role: "agent" });
});

test("voice accept rejects a mismatched returned call and closes the prepared leg", async () => {
  const resources = { close: vi.fn().mockResolvedValue(undefined), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const room = client("agent", {
    acceptCall: vi.fn().mockResolvedValue({ ...voiceConnecting, callId: "call_other_1234" }),
    getCurrentOffer: vi.fn().mockResolvedValue(voiceOffering),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Accept call" }));

  await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());
  expect(mediaFakes.retainPrepared).not.toHaveBeenCalled();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The returned voice call did not match this signed offer.",
  );
});

test("known voice-start rejection closes prepared media without creating a call handoff", async () => {
  const resources = { close: vi.fn().mockResolvedValue(undefined), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const room = client("caller", {
    startCall: vi.fn().mockRejectedValue({ status: 409, code: "AGENT_UNAVAILABLE", message: "The Agent is unavailable." }),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Start voice call" }));

  await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());
  expect(mediaFakes.retainPrepared).not.toHaveBeenCalled();
  expect(await screen.findByRole("alert")).toHaveTextContent("The Agent is unavailable.");
});

test("unmount during a pending voice start closes preflight media and cannot resurrect it", async () => {
  let resolveStart: ((call: CallResponse) => void) | undefined;
  const resources = { close: vi.fn().mockResolvedValue(undefined), closed: false };
  mediaFakes.preflight.mockResolvedValue(resources);
  const startCall = vi.fn().mockReturnValue(new Promise<CallResponse>(resolve => {
    resolveStart = resolve;
  }));
  const room = client("caller", { startCall });
  const view = render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Start voice call" }));
  await waitFor(() => expect(startCall).toHaveBeenCalledOnce());
  view.unmount();
  await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());
  resolveStart?.(voiceOffering);
  await act(async () => { await Promise.resolve(); });

  expect(mediaFakes.retainPrepared).not.toHaveBeenCalled();
  expect(resources.close).toHaveBeenCalledOnce();
});

test("Caller discards Agent-only assistance even if it appears in a replay response", async () => {
  const created: HeadlessCompanionClient[] = [];
  const leakedGuidance = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "guidance_12345678",
    conversationId: active.callId,
    sequence: 3,
    occurredAt: "2026-08-29T12:00:06Z",
    kind: "companion.surface.upsert",
    payload: { type: "proactive_guidance" as const, contentId: "private_12345678", guidanceId: "private_12345678", title: "Agent private guidance" },
  };
  const room = client("caller", {
    getCurrentSession: vi.fn().mockResolvedValue(session("caller", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    getEvents: vi.fn().mockResolvedValue({
      conversationId: active.callId,
      events: [leakedGuidance],
      latestSequence: 3,
      nextSequence: 3,
      replayComplete: true,
    }),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} />);
  await waitFor(() => expect(room.getEvents).toHaveBeenCalled());

  expect(created).toHaveLength(0);
  expect(screen.getByLabelText("Caller message")).toBeEnabled();
  expect(screen.queryByText("Agent private guidance")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Agent message")).not.toBeInTheDocument();
});

test("lost message response retries the same message and mutation IDs with the latest cursor", async () => {
  vi.useFakeTimers();
  const sendMessage = vi.fn()
    .mockRejectedValueOnce({ status: 503, code: "MESSAGE_OUTCOME_UNKNOWN", message: "Delivery is being reconciled." })
    .mockResolvedValueOnce({
      schemaVersion: "companion_event_v1",
      eventId: "message_event_1234",
      conversationId: active.callId,
      sequence: 5,
      occurredAt: "2026-08-29T12:00:07Z",
      kind: "message.upsert",
      payload: { type: "human_message", messageId: "message_12345678", authorRole: "end_user", text: "Hello" },
    });
  const replayAtFour = {
    conversationId: active.callId,
    events: [{
      schemaVersion: "companion_event_v1" as const,
      eventId: "cursor_event_12345678",
      conversationId: active.callId,
      sequence: 4,
      occurredAt: "2026-08-29T12:00:06Z",
      kind: "message.upsert",
      payload: { type: "human_message" as const, messageId: "peer_message_1234", authorRole: "human_agent" as const, text: "Ready" },
    }],
    latestSequence: 4,
    nextSequence: 4,
    replayComplete: true,
  };
  const room = client("caller", {
    getCurrentSession: vi.fn().mockResolvedValue(session("caller", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    getEvents: vi.fn()
      .mockResolvedValueOnce({ conversationId: active.callId, events: [], latestSequence: 0, nextSequence: 0, replayComplete: true })
      .mockResolvedValue(replayAtFour),
    sendMessage,
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
  const input = screen.getByLabelText("Caller message");

  fireEvent.change(input, { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Caller" }));
  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
  expect(screen.getByRole("alert")).toHaveTextContent("Delivery is being reconciled.");
  await act(async () => vi.advanceTimersByTimeAsync(2_000));
  fireEvent.click(screen.getByRole("button", { name: "Retry message" }));

  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
  expect(sendMessage).toHaveBeenCalledTimes(2);
  expect(sendMessage.mock.calls[1]?.[2].messageId).toBe(sendMessage.mock.calls[0]?.[2].messageId);
  expect(sendMessage.mock.calls[1]?.[2].idempotencyKey).toBe(sendMessage.mock.calls[0]?.[2].idempotencyKey);
  expect(sendMessage.mock.calls[1]?.[2].lastSequence).toBe(4);
});

test("a stale-lease control conflict reclaims the lease and retries the same message once, transparently", async () => {
  const sendMessage = vi.fn()
    .mockRejectedValueOnce({ status: 409, code: "STALE_CONTROLLER", message: "This tab no longer controls the session." })
    .mockResolvedValueOnce({
      schemaVersion: "companion_event_v1",
      eventId: "message_event_1234",
      conversationId: active.callId,
      sequence: 5,
      occurredAt: "2026-08-29T12:00:07Z",
      kind: "message.upsert",
      payload: { type: "human_message", messageId: "message_12345678", authorRole: "end_user", text: "Hello" },
    });
  const claimController = vi.fn().mockResolvedValue({ epoch: 3, leaseExpiresAt: "2026-08-29T12:01:00Z" });
  const room = client("caller", {
    getCurrentSession: vi.fn().mockResolvedValue(session("caller", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    claimController,
    sendMessage,
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  const input = await screen.findByLabelText("Caller message");

  fireEvent.change(input, { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Caller" }));

  await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));
  expect(claimController).toHaveBeenCalledWith(false);
  expect(sendMessage.mock.calls[1]?.[1]).toEqual({ controllerId: room.controllerId, epoch: 3 });
  expect(sendMessage.mock.calls[1]?.[2].idempotencyKey).toBe(sendMessage.mock.calls[0]?.[2].idempotencyKey);
  expect(sendMessage.mock.calls[1]?.[2].messageId).toBe(sendMessage.mock.calls[0]?.[2].messageId);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Retry message" })).not.toBeInTheDocument();
});

test("a second control conflict after reclaiming is surfaced once, without looping", async () => {
  const sendMessage = vi.fn()
    .mockRejectedValueOnce({ status: 409, code: "STALE_CONTROLLER", message: "This tab no longer controls the session." })
    .mockRejectedValueOnce({ status: 409, code: "SESSION_CONTROLLED_ELSEWHERE", message: "This session is already controlled by another tab." });
  const claimController = vi.fn().mockResolvedValue({ epoch: 3, leaseExpiresAt: "2026-08-29T12:01:00Z" });
  const room = client("caller", {
    getCurrentSession: vi.fn().mockResolvedValue(session("caller", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    claimController,
    sendMessage,
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  const input = await screen.findByLabelText("Caller message");

  fireEvent.change(input, { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Caller" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("This session is already controlled by another tab.");
  expect(sendMessage).toHaveBeenCalledTimes(2);
  expect(claimController).toHaveBeenCalledTimes(1);
});

test("a lapsed lease under our own persisted controller id is reclaimed on load instead of showing Tab Recovery", async () => {
  // The server answers controlledByThisTab=false whenever the lease has
  // expired — even when the lease still names this tab's persisted id (a
  // reload, or a tab hidden past timer throttling). A plain claim renews it.
  const lapsed = { ...session("agent", active.callId), controller: { controlledByThisTab: false, epoch: 2, leaseExpiresAt: "2026-08-29T11:59:00Z" } };
  const getCurrentSession = vi.fn()
    .mockResolvedValueOnce(lapsed)
    .mockResolvedValue(session("agent", active.callId));
  const claimController = vi.fn().mockResolvedValue({ epoch: 2, leaseExpiresAt: "2026-08-29T12:01:00Z" });
  const room = client("agent", { getCurrentSession, claimController, getCall: vi.fn().mockResolvedValue(active) });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  expect(await screen.findByLabelText("Agent message")).toBeVisible();
  expect(claimController).toHaveBeenCalledWith(false);
  expect(screen.queryByText("This seat is active in another tab. Return there or explicitly take over here.")).not.toBeInTheDocument();
});

test("a seat genuinely held by another tab still shows Tab Recovery after one refused reclaim", async () => {
  const held = { ...session("agent"), controller: { controlledByThisTab: false, epoch: 5, leaseExpiresAt: "2026-08-29T12:00:30Z" } };
  const claimController = vi.fn()
    .mockRejectedValue({ status: 409, code: "SESSION_CONTROLLED_ELSEWHERE", message: "This session is already controlled by another tab." });
  const room = client("agent", { getCurrentSession: vi.fn().mockResolvedValue(held), claimController });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  expect(await screen.findByText("This seat is active in another tab. Return there or explicitly take over here.")).toBeVisible();
  expect(claimController).toHaveBeenCalledTimes(1);
  expect(claimController).toHaveBeenCalledWith(false);
});

test("StrictMode owns one active stream and cleanup disconnects it", async () => {
  const created: HeadlessCompanionClient[] = [];
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
  });
  const view = render(<StrictMode><RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} /></StrictMode>);
  await waitFor(() => expect(created).toHaveLength(2));
  await waitFor(() => expect(created.filter(kit => kit.state.isStreaming)).toHaveLength(1));
  const activeClient = created.find(kit => kit.state.isStreaming)!;

  view.unmount();

  expect(activeClient.state.isStreaming).toBe(false);
});

test("Caller retries an ambiguous start with the same mutation identity", async () => {
  const startCall = vi.fn()
    .mockRejectedValueOnce({ status: 503, code: "CALL_OUTCOME_UNKNOWN", message: "Call start is being reconciled." })
    .mockResolvedValueOnce(offering);
  const room = client("caller", { startCall });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  const start = await screen.findByRole("button", { name: "Start text call" });

  fireEvent.click(start);
  expect(await screen.findByRole("alert")).toHaveTextContent("Call start is being reconciled.");
  fireEvent.click(screen.getByRole("button", { name: "Start text call" }));

  expect(await screen.findByText("Waiting for the Agent to accept")).toBeVisible();
  expect(startCall).toHaveBeenCalledTimes(2);
  expect(startCall.mock.calls[1]?.[2]).toBe(startCall.mock.calls[0]?.[2]);
});

test("server-confirmed reset returns to the signed room for a repeat call", async () => {
  const complete = { ...active, state: "complete" as const, endedAt: "2026-08-29T12:01:00Z" };
  const room = client("caller", {
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("caller", active.callId))
      .mockResolvedValue(session("caller")),
    getCall: vi.fn().mockResolvedValue(active),
    resetCall: vi.fn().mockResolvedValue(complete),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);
  expect(await screen.findByLabelText("Caller message")).toBeEnabled();

  fireEvent.click(screen.getByRole("button", { name: "Reset conversation" }));
  expect(await screen.findByText("Conversation ended")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Return to room" }));

  expect(await screen.findByRole("button", { name: "Start text call" })).toBeEnabled();
  expect(room.resetCall).toHaveBeenCalledWith(active.callId, { controllerId: room.controllerId, epoch: 2 }, expect.stringMatching(/^reset_/));
});

test("guidance adoption stages an editable draft and sends only after the agent confirms", async () => {
  const guidance = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "guidance_event_1234",
    conversationId: active.callId,
    sequence: 2,
    occurredAt: "2026-08-29T12:00:06Z",
    kind: "companion.surface.upsert",
    payload: {
      type: "proactive_guidance" as const,
      contentId: "guidance_content_1234",
      guidanceId: "guidance_12345678",
      title: "Confirm the next step",
      suggestedReply: { text: "I can help with that." },
    },
  };
  const sent = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "agent_message_event_1234",
    conversationId: active.callId,
    sequence: 3,
    occurredAt: "2026-08-29T12:00:07Z",
    kind: "message.upsert",
    payload: { type: "human_message" as const, messageId: "agent_message_1234", authorRole: "human_agent" as const, text: "I can help with that." },
  };
  const created: HeadlessCompanionClient[] = [];
  const sendMessage = vi.fn().mockResolvedValue(sent);
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    getEvents: vi.fn().mockResolvedValue({ conversationId: active.callId, events: [guidance], latestSequence: 2, nextSequence: 2, replayComplete: true }),
    sendMessage,
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} />);
  const useReply = await screen.findByRole("button", { name: "Use suggested reply" });
  const feedback = vi.spyOn(created[0]!, "submitFeedback").mockResolvedValue(undefined);

  fireEvent.click(useReply);
  expect(sendMessage).not.toHaveBeenCalled();
  const composer = screen.getByRole("textbox", { name: "Agent message" });
  expect(composer).toHaveValue("I can help with that.");
  fireEvent.change(composer, { target: { value: "Here is my reviewed answer." } });
  fireEvent.click(screen.getByRole("button", { name: "Send as Agent" }));

  await waitFor(() => expect(sendMessage).toHaveBeenCalledOnce());
  await waitFor(() => expect(feedback).toHaveBeenCalledWith("guidance_12345678", "CLICKED_AND_COPIED"));
  expect(sendMessage.mock.invocationCallOrder[0]).toBeLessThan(feedback.mock.invocationCallOrder[0]!);
  expect(feedback.mock.calls[0]).toHaveLength(2);
});

test("approving a pending gate on the Agent seat posts the kit's gate confirmation", async () => {
  // REQ-C6: the native panel's Approve must reach the kit client, which the
  // BFF turns into the provider CONFIRM. The paired host used to leave
  // onDecideGate unwired, so the card rendered with a disabled button.
  const pending = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "gate_event_1234",
    conversationId: active.callId,
    sequence: 2,
    occurredAt: "2026-08-29T12:00:06Z",
    kind: "gate.pending",
    payload: {
      type: "gate_pending" as const,
      gate: {
        id: "tool-execution-1234",
        gateId: "tool-execution-1234",
        executionId: "tool-execution-1234",
        actionDescription: "Pre-fill a preview-only card-reissue action.",
        parameterSummary: { member_id: "•••" },
        status: "PENDING" as const,
        timestamp: "2026-08-29T12:00:06Z",
      },
    },
  };
  const created: HeadlessCompanionClient[] = [];
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    getEvents: vi.fn().mockResolvedValue({ conversationId: active.callId, events: [pending], latestSequence: 2, nextSequence: 2, replayComplete: true }),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} />);
  const approve = await screen.findByRole("button", { name: "Approve" });
  expect(approve).toBeEnabled();
  const confirmGate = vi.spyOn(created[0]!, "confirmGate").mockResolvedValue(undefined);

  fireEvent.click(approve);

  await waitFor(() => expect(confirmGate).toHaveBeenCalledWith("tool-execution-1234", true, undefined));
});

test("standalone smart replies remain visibly non-adoptable because reply IDs are not feedback targets", async () => {
  const smartReply = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "smart_reply_event_1234",
    conversationId: active.callId,
    sequence: 2,
    occurredAt: "2026-08-29T12:00:06Z",
    kind: "companion.surface.upsert",
    payload: { type: "smart_reply" as const, replies: [{ replyId: "reply_12345678", text: "Unsupported adoption" }] },
  };
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
    getEvents: vi.fn().mockResolvedValue({ conversationId: active.callId, events: [smartReply], latestSequence: 2, nextSequence: 2, replayComplete: true }),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory()} />);

  const reply = await screen.findByRole("button", { name: "Unsupported adoption" });
  expect(reply).toBeDisabled();
  expect(reply).toHaveAttribute("title", "Smart-reply adoption is not available in this runtime.");
});

test("ambiguous Agent inquiry retries with the same mutation identity", async () => {
  const created: HeadlessCompanionClient[] = [];
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} />);
  const composer = await screen.findByLabelText("Message your Companion");
  const ask = vi.spyOn(created[0]!, "ask")
    .mockRejectedValueOnce({ status: 503, code: "INQUIRY_OUTCOME_UNKNOWN", message: "Inquiry delivery is uncertain." })
    .mockResolvedValueOnce(undefined);

  fireEvent.change(composer, { target: { value: "What should I do next?" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Inquiry delivery is uncertain.");
  fireEvent.click(screen.getByRole("button", { name: "Retry Agent Assist action" }));

  await waitFor(() => expect(ask).toHaveBeenCalledTimes(2));
  expect(ask.mock.calls[1]?.[1]).toEqual(ask.mock.calls[0]?.[1]);
  expect(ask.mock.calls[0]?.[1]?.inquiryId).toMatch(/^inquiry_/);
});

test("ambiguous summary generation retries with the same mutation identity", async () => {
  const created: HeadlessCompanionClient[] = [];
  const room = client("agent", {
    getCurrentSession: vi.fn().mockResolvedValue(session("agent", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
  });
  render(<RoomPreview mode="live" client={room} kitClientFactory={mockKitFactory(created)} />);
  const summary = await screen.findByRole("tab", { name: "Summary" });
  const generateSummary = vi.spyOn(created[0]!, "generateSummary")
    .mockRejectedValueOnce({ status: 503, code: "SUMMARY_OUTCOME_UNKNOWN", message: "Summary generation is uncertain." })
    .mockResolvedValueOnce(undefined);

  fireEvent.click(summary);
  fireEvent.click(screen.getByRole("button", { name: "Generate summary" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Summary generation is uncertain.");
  fireEvent.click(screen.getByRole("button", { name: "Retry Agent Assist action" }));

  await waitFor(() => expect(generateSummary).toHaveBeenCalledTimes(2));
  expect(generateSummary.mock.calls[1]?.[1]).toEqual(generateSummary.mock.calls[0]?.[1]);
  expect(generateSummary.mock.calls[0]?.[1]?.idempotencyKey).toMatch(/^summary_/);
});

test("Agent incoming offer shows modality badge and active Caller chat shows Web chat status", async () => {
  const callerRoom = client("caller", {
    getCurrentSession: vi.fn().mockResolvedValue(session("caller", active.callId)),
    getCall: vi.fn().mockResolvedValue(active),
  });
  const callerView = render(<RoomPreview mode="live" client={callerRoom} kitClientFactory={mockKitFactory()} />);
  expect(await screen.findByText("Web chat")).toBeVisible();
  expect(screen.queryByText("Voice unavailable")).not.toBeInTheDocument();
  callerView.unmount();

  const agentRoom = client("agent", {
    getCurrentOffer: vi.fn().mockResolvedValue(voiceOffering),
  });
  render(<RoomPreview mode="live" client={agentRoom} kitClientFactory={mockKitFactory()} />);
  expect(await screen.findByRole("heading", { name: "Incoming voice call" })).toBeVisible();
  expect(screen.getByText(/web voice · live 2-browser audio/i)).toBeVisible();
});
