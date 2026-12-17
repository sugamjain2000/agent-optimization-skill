import {
  HeadlessCompanionClient,
  type ClientEventSource,
  type ClientTransportConfig,
} from "@gecx/companion-kit";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { StrictMode, type PropsWithChildren } from "react";
import { afterEach, expect, test, vi } from "vitest";

import {
  PresenterApiError,
  type PresenterAccessClient,
  type PresenterCallResponse,
  type PresenterReplayResponse,
} from "./presenterApi";
import type { ReadinessFetcher } from "./presenterReadiness";
import { useLiveConsole } from "./useLiveConsole";
import type { VoiceResourceEvent, VoiceResourcePort } from "../../media/VoiceMediaResources";
import { ControlsPanel } from "../../cockpit/controls/ControlsPanel";

const session = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  roomGeneration: 1,
  runtimeRevision: 3,
  state: "active" as const,
  sessionExpiresAt: "2026-08-30T00:00:00Z",
  controllerEpoch: 4,
  controllerLeaseExpiresAt: "2026-08-29T15:00:30Z",
};

const call: PresenterCallResponse = {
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
};

class SilentWebSocket {
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static instances: SilentWebSocket[] = [];

  binaryType: BinaryType = "blob";
  bufferedAmount = 0;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent<unknown>) => void) | null = null;
  onopen: ((event: Event) => void) | null = null;
  readyState = 0;

  constructor(readonly url: string) {
    SilentWebSocket.instances.push(this);
  }

  close() {
    this.readyState = 3;
  }

  message(value: string) {
    this.onmessage?.(new MessageEvent("message", { data: value }));
  }

  open() {
    this.readyState = SilentWebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }

  send() {}
}

afterEach(() => {
  SilentWebSocket.instances = [];
  vi.unstubAllGlobals();
});

const callerEvent = {
  schemaVersion: "companion_event_v1" as const,
  eventId: "presenter-event-0001",
  conversationId: call.callId,
  sequence: 1,
  occurredAt: "2026-08-29T15:00:01Z",
  kind: "message.upsert",
  payload: {
    type: "human_message" as const,
    messageId: "presenter-message-0001",
    authorRole: "end_user" as const,
    text: "Hello",
  },
};

function access(overrides: Partial<PresenterAccessClient> = {}): PresenterAccessClient {
  return {
    controllerId: "presenter-tab-0001",
    primeBrowser: vi.fn().mockResolvedValue(undefined),
    recoverSession: vi.fn().mockResolvedValue(session),
    createSession: vi.fn().mockResolvedValue(session),
    getCurrentSession: vi.fn().mockResolvedValue(session),
    claimController: vi.fn().mockResolvedValue({
      epoch: 4,
      leaseExpiresAt: "2026-08-29T15:00:30Z",
    }),
    getCurrentCall: vi.fn().mockResolvedValue(null),
    startCall: vi.fn().mockResolvedValue(call),
    getCall: vi.fn().mockResolvedValue(call),
    endCall: vi.fn().mockResolvedValue({ ...call, state: "complete" }),
    resetCall: vi.fn().mockResolvedValue({ ...call, state: "complete" }),
    getEvents: vi.fn().mockResolvedValue({
      conversationId: call.callId,
      events: [callerEvent],
      latestSequence: 1,
      nextSequence: 1,
      replayComplete: true,
    }),
    sendMessage: vi.fn().mockImplementation((_callId, _authority, request) => Promise.resolve({
      ...callerEvent,
      eventId: `event-${request.messageId}`,
      sequence: request.authorRole === "end_user" ? 2 : 3,
      payload: {
        ...callerEvent.payload,
        messageId: request.messageId,
        authorRole: request.authorRole,
        text: request.text,
      },
    })),
    ...overrides,
  };
}

function kitFactory(configs: ClientTransportConfig[], clients: HeadlessCompanionClient[] = []) {
  return (config: ClientTransportConfig) => {
    configs.push(config);
    const client = new HeadlessCompanionClient({ ...config, transport: "mock" });
    clients.push(client);
    return client;
  };
}

function voiceResources(): VoiceResourcePort & { close: ReturnType<typeof vi.fn> } {
  return {
    closed: false,
    muted: true,
    close: vi.fn(async () => undefined),
    onEvent: (_listener: (event: VoiceResourceEvent) => void) => () => undefined,
    playPeerFrame: () => undefined,
    resetPlayback: () => undefined,
    resumePlayback: async () => undefined,
    setFrameListener: () => undefined,
    setMuted: () => undefined,
  };
}

function configuredReadiness(): ReadinessFetcher {
  return vi.fn(async () => new Response(JSON.stringify({
    capabilities: { presenter_voice: "configured" },
  }), {
    headers: { "Content-Type": "application/json" },
    status: 200,
  }));
}

function telephonyReadiness(): ReadinessFetcher {
  return vi.fn(async () => new Response(JSON.stringify({
    capabilities: {
      paired_runtime: "ready",
      presenter_voice: "configured",
      telephony: "ready",
    },
  }), {
    headers: { "Content-Type": "application/json" },
    status: 200,
  }));
}

function presenterReady(role: "caller" | "agent", generation: number): string {
  return JSON.stringify({
    callId: call.callId,
    frameDurationMs: 20,
    generation,
    muted: true,
    peerConnection: "not_required",
    role,
    sampleRateHertz: 16_000,
    schemaVersion: "media_protocol_v1",
    type: "ready",
  });
}

test("opens presenter media after protected replay while Kit SSE is still silent", async () => {
  vi.stubGlobal("WebSocket", SilentWebSocket);
  const voiceCall: PresenterCallResponse = {
    ...call,
    activeAt: null,
    modality: "voice",
    state: "connecting",
  };
  let resolveReplay!: (value: PresenterReplayResponse) => void;
  const replay = new Promise<PresenterReplayResponse>((resolve) => { resolveReplay = resolve; });
  let rejectRenewal!: (reason: unknown) => void;
  const renewal = new Promise<never>((_resolve, reject) => { rejectRenewal = reject; });
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockReturnValue(renewal);
  const endCall = vi.fn().mockReturnValue(new Promise<PresenterCallResponse>(() => undefined));
  const api = access({
    claimController,
    endCall,
    getEvents: vi.fn().mockReturnValue(replay),
    startCall: vi.fn().mockResolvedValue(voiceCall),
  });
  const resources = voiceResources();
  const clients: HeadlessCompanionClient[] = [];
  const stalledKitFactory = (config: ClientTransportConfig) => {
    const client = new HeadlessCompanionClient({ ...config, transport: "mock" });
    vi.spyOn(client, "connect").mockReturnValue(new Promise<void>(() => undefined));
    clients.push(client);
    return client;
  };
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: stalledKitFactory,
    presenterReadinessFetch: configuredReadiness(),
    presenterVoicePrepareResources: async () => resources,
    renewalMs: 50,
  }));

  await waitFor(() => expect(view.result.current.phase).toBe("ready"));
  await waitFor(() => expect(view.result.current.voiceAvailable).toBe(true));
  act(() => view.result.current.setSelectedModality("voice"));
  act(() => view.result.current.actions.onStart?.());

  await waitFor(() => expect(api.getEvents).toHaveBeenCalled());
  expect(SilentWebSocket.instances).toHaveLength(0);
  await act(async () => {
    resolveReplay({
      conversationId: call.callId,
      events: [],
      latestSequence: 0,
      nextSequence: 0,
      replayComplete: true,
    });
    await Promise.resolve();
  });
  await waitFor(() => expect(SilentWebSocket.instances).toHaveLength(2));
  expect(view.result.current.replayReady).toBe(false);
  expect(clients.some((client) => client.state.isStreaming)).toBe(false);
  expect(SilentWebSocket.instances.map((socket) => new URL(socket.url).pathname)).toEqual([
    `/api/demo/presenter/calls/${call.callId}/media/caller`,
    `/api/demo/presenter/calls/${call.callId}/media/agent`,
  ]);
  const [callerSocket, agentSocket] = SilentWebSocket.instances;
  act(() => {
    callerSocket!.open();
    agentSocket!.open();
    callerSocket!.message(presenterReady("caller", 10));
    agentSocket!.message(presenterReady("agent", 11));
    callerSocket!.message(JSON.stringify({
      callId: call.callId,
      generation: 10,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    }));
  });

  await waitFor(() => expect(view.result.current.voice.state.ready).toBe(true));
  expect(view.result.current.chrome.stage).toBe("active_voice");
  expect(view.result.current.chrome.transcript).toHaveLength(0);
  const controls = render(<ControlsPanel
    chrome={view.result.current.chrome}
    onEnd={view.result.current.actions.onEnd}
  />);
  const endButton = screen.getByRole("button", { name: /end conversation/i });
  expect(endButton).toBeEnabled();
  fireEvent.click(endButton);
  fireEvent.click(screen.getByRole("button", { name: "Confirm end" }));
  await waitFor(() => expect(endCall).toHaveBeenCalledWith(
    call.callId,
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^end_/),
  ));
  controls.unmount();

  await waitFor(() => expect(claimController).toHaveBeenCalledTimes(2));
  await act(async () => {
    rejectRenewal(new PresenterApiError(
      409,
      "STALE_PRESENTER_CONTROLLER",
      "Another tab controls this presenter session.",
    ));
    await Promise.resolve();
  });
  await waitFor(() => expect(view.result.current.phase).toBe("takeover"));
  expect(view.result.current.voice.state.ready).toBe(false);
  expect(view.result.current.chrome.stage).toBe("starting");

  view.unmount();
  await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());
  expect(SilentWebSocket.instances.every((socket) => socket.readyState === 3)).toBe(true);
});

test("enables protected text turns after replay while Kit SSE is still silent", async () => {
  const api = access();
  const stalledKitFactory = (config: ClientTransportConfig) => {
    const client = new HeadlessCompanionClient({ ...config, transport: "mock" });
    vi.spyOn(client, "connect").mockReturnValue(new Promise<void>(() => undefined));
    return client;
  };
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: stalledKitFactory,
  }));

  await waitFor(() => expect(view.result.current.phase).toBe("ready"));
  act(() => view.result.current.actions.onStart?.());
  await waitFor(() => expect(api.getEvents).toHaveBeenCalled());

  expect(view.result.current.replayReady).toBe(false);
  expect(view.result.current.actions.onSendTurn).toBeTypeOf("function");
  act(() => view.result.current.actions.onSendTurn?.("end_user", "Caller turn"));
  await waitFor(() => expect(api.sendMessage).toHaveBeenCalledOnce());
});

test("keeps a non-ready reconnecting presenter voice call non-active", async () => {
  const reconnectingVoiceCall: PresenterCallResponse = {
    ...call,
    modality: "voice",
    state: "reconnecting",
  };
  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(reconnectingVoiceCall) });
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
  }));

  await waitFor(() => expect(view.result.current.call?.state).toBe("reconnecting"));
  expect(view.result.current.voice.state.ready).toBe(false);
  expect(view.result.current.chrome.stage).toBe("starting");
});

test("reads configured presenter voice without delaying protected chat startup", async () => {
  let resolveReadiness!: (response: Response) => void;
  const readiness = new Promise<Response>((resolve) => { resolveReadiness = resolve; });
  const readinessFetch = vi.fn<ReadinessFetcher>(() => readiness);
  const api = access();
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: readinessFetch,
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  expect(result.current.voiceAvailable).toBe(false);
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "chat",
    expect.any(Object),
    expect.stringMatching(/^start_/),
    undefined,
  ));

  resolveReadiness(new Response(JSON.stringify({
    capabilities: { presenter_voice: "configured" },
  }), { status: 200 }));
  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  expect(readinessFetch).toHaveBeenCalledOnce();
});

test("keeps presenter voice unavailable and cannot be bypassed when readiness fails closed", async () => {
  const api = access();
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: vi.fn(async () => new Response(JSON.stringify({
      capabilities: { presenter_voice: "unavailable", paired_voice: "configured" },
    }), { status: 200 })),
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  act(() => result.current.setSelectedModality("voice"));
  expect(result.current.selectedModality).toBe("chat");
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "chat",
    expect.any(Object),
    expect.stringMatching(/^start_/),
    undefined,
  ));
});

test("starts only protected chat, replays before use, and configures presenter Kit authority", async () => {
  const api = access();
  const configs: ClientTransportConfig[] = [];
  const factory = kitFactory(configs);
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: factory,
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(result.current.call?.callId).toBe(call.callId));
  await waitFor(() => expect(result.current.replayReady).toBe(true));

  expect(api.startCall).toHaveBeenCalledWith(
    "chat",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    undefined,
  );
  const activeConfig = configs.find((config) => config.conversationId === call.callId);
  expect(activeConfig).toMatchObject({
    baseUrl: "/api/demo/presenter/kit",
    transport: "sse",
    withCredentials: true,
    controllerHeaders: {
      controllerId: "X-Presenter-Controller-ID",
      controllerEpoch: "X-Presenter-Controller-Epoch",
    },
  });
  expect(await activeConfig?.requestContext?.()).toEqual({
    controllerId: "presenter-tab-0001",
    controllerEpoch: 4,
  });
  expect(result.current.chrome.transcript).toHaveLength(1);
  expect(result.current.voiceAvailable).toBe(false);
});

test("does not start a call when delayed microphone permission resolves after unmount", async () => {
  const api = access();
  const resources = voiceResources();
  let resolve!: (value: VoiceResourcePort) => void;
  const delayed = new Promise<VoiceResourcePort>((done) => { resolve = done; });
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
    presenterVoicePrepareResources: () => delayed,
  }));
  await waitFor(() => expect(view.result.current.phase).toBe("ready"));
  await waitFor(() => expect(view.result.current.voiceAvailable).toBe(true));
  act(() => view.result.current.setSelectedModality("voice"));
  act(() => view.result.current.actions.onStart?.());
  view.unmount();
  resolve(resources);
  await Promise.resolve();
  await Promise.resolve();

  expect(api.startCall).not.toHaveBeenCalled();
  expect(resources.close).toHaveBeenCalledOnce();
});

test("does not start when presenter authority is lost during delayed microphone permission", async () => {
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockRejectedValue(new PresenterApiError(
      409,
      "STALE_PRESENTER_CONTROLLER",
      "Another tab controls this presenter session.",
    ));
  const api = access({ claimController });
  const resources = voiceResources();
  let resolve!: (value: VoiceResourcePort) => void;
  const delayed = new Promise<VoiceResourcePort>((done) => { resolve = done; });
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
    presenterVoicePrepareResources: () => delayed,
    renewalMs: 100,
  }));
  await waitFor(() => expect(result.current.phase).toBe("ready"));
  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  act(() => result.current.setSelectedModality("voice"));
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(result.current.phase).toBe("takeover"));
  resolve(resources);
  await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());

  expect(api.startCall).not.toHaveBeenCalled();
});

test("surfaces microphone denial before POST and allows a later retry", async () => {
  const voiceCall = { ...call, modality: "voice" as const };
  const api = access({ startCall: vi.fn().mockResolvedValue(voiceCall) });
  const resources = voiceResources();
  const prepare = vi.fn()
    .mockRejectedValueOnce(new Error("Microphone access is required for presenter voice."))
    .mockResolvedValueOnce(resources);
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
    presenterVoicePrepareResources: prepare,
  }));
  await waitFor(() => expect(result.current.phase).toBe("ready"));
  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  act(() => result.current.setSelectedModality("voice"));
  act(() => result.current.actions.onStart?.());

  await waitFor(() => expect(result.current.notice).toMatch(/microphone access/i));
  expect(api.startCall).not.toHaveBeenCalled();
  expect(result.current.starting).toBe(false);
  expect(result.current.actions.onStart).toBeTypeOf("function");

  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "voice",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    "browser_microphone",
  ));
});

test("a chooser surface sends the operator's selected phone transport without microphone preparation", async () => {
  const phoneCall = {
    ...call,
    audioTransport: "twilio_phone" as const,
    modality: "voice" as const,
  };
  const api = access({ startCall: vi.fn().mockResolvedValue(phoneCall) });
  const prepare = vi.fn().mockResolvedValue(voiceResources());
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: telephonyReadiness(),
    presenterVoicePrepareResources: prepare,
    surface: { composers: "both", seating: "paired", transport: "chooser" },
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  expect(result.current.telephonyAvailable).toBe(true);
  expect(result.current.pairedAvailable).toBe(true);
  act(() => result.current.setSelectedTransport("twilio_phone"));
  expect(result.current.selectedTransport).toBe("twilio_phone");
  act(() => result.current.setSelectedModality("voice"));
  act(() => result.current.actions.onStart?.());

  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "voice",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    "twilio_phone",
  ));
  expect(prepare).not.toHaveBeenCalled();
});

test("a chooser surface defaults to the browser microphone and keeps its preflight", async () => {
  const api = access({
    startCall: vi.fn().mockResolvedValue({ ...call, modality: "voice" }),
  });
  const prepare = vi.fn().mockResolvedValue(voiceResources());
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: telephonyReadiness(),
    presenterVoicePrepareResources: prepare,
    surface: { composers: "both", seating: "paired", transport: "chooser" },
  }));

  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  act(() => result.current.setSelectedModality("voice"));
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(prepare).toHaveBeenCalled());
  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "voice",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    "browser_microphone",
  ));
});

test("a phone-pinned surface derives the transport and ignores the runtime setter", async () => {
  const phoneCall = {
    ...call,
    audioTransport: "twilio_phone" as const,
    modality: "voice" as const,
  };
  const api = access({ startCall: vi.fn().mockResolvedValue(phoneCall) });
  const prepare = vi.fn().mockResolvedValue(voiceResources());
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: telephonyReadiness(),
    presenterVoicePrepareResources: prepare,
    surface: { composers: "both", seating: "paired", transport: "phone" },
  }));

  await waitFor(() => expect(result.current.voiceAvailable).toBe(true));
  act(() => result.current.setSelectedTransport("browser_microphone"));
  expect(result.current.selectedTransport).toBe("browser_microphone");
  act(() => result.current.setSelectedModality("voice"));
  act(() => result.current.actions.onStart?.());

  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "voice",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    "twilio_phone",
  ));
  expect(prepare).not.toHaveBeenCalled();
});

test("a paired-pinned surface cannot start a presenter voice call", async () => {
  const api = access();
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
    surface: { composers: "both", seating: "paired", transport: "paired" },
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  await waitFor(() => expect(result.current.voiceAvailable).toBe(false));
  act(() => result.current.setSelectedModality("voice"));
  expect(result.current.selectedModality).toBe("chat");
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(api.startCall).toHaveBeenCalled());
  expect(api.startCall).toHaveBeenCalledWith(
    "chat",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    undefined,
  );
});

test("voice stays unselectable when the pinned phone surface lacks telephony readiness", async () => {
  const api = access();
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
    presenterReadinessFetch: configuredReadiness(),
    surface: { composers: "both", seating: "paired", transport: "phone" },
  }));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  await waitFor(() => expect(result.current.telephonyAvailable).toBe(false));
  expect(result.current.voiceAvailable).toBe(false);
  act(() => result.current.setSelectedModality("voice"));
  expect(result.current.selectedModality).toBe("chat");
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(api.startCall).toHaveBeenCalledWith(
    "chat",
    { controllerId: "presenter-tab-0001", epoch: 4 },
    expect.stringMatching(/^start_/),
    undefined,
  ));
});

test("clears an already-terminal presenter call locally instead of posting a second terminal intent", async () => {
  const terminal = { ...call, state: "complete" as const, endedAt: "2026-08-29T15:01:00Z" };
  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(terminal) });
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: kitFactory([]),
  }));

  await waitFor(() => expect(result.current.call?.state).toBe("complete"));
  act(() => result.current.actions.onReset?.());
  await waitFor(() => expect(result.current.call).toBeNull());

  expect(api.resetCall).not.toHaveBeenCalled();
});

test("serializes rapid Caller and Agent turns so the second advances lastSequence", async () => {
  let resolveFirst!: (value: typeof callerEvent) => void;
  const firstResponse = new Promise<typeof callerEvent>((resolve) => {
    resolveFirst = resolve;
  });
  const sendMessage = vi.fn()
    .mockReturnValueOnce(firstResponse)
    .mockImplementationOnce((_callId, _authority, request) => Promise.resolve({
      ...callerEvent,
      eventId: "presenter-event-0002",
      sequence: 3,
      payload: {
        ...callerEvent.payload,
        messageId: request.messageId,
        authorRole: request.authorRole,
        text: request.text,
      },
    }));
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    sendMessage,
  });
  const factory = kitFactory([]);
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: factory,
  }));

  await waitFor(() => expect(result.current.replayReady).toBe(true));
  act(() => {
    result.current.actions.onSendTurn?.("end_user", "Caller turn");
    result.current.actions.onSendTurn?.("human_agent", "Agent turn");
  });
  expect(sendMessage).toHaveBeenCalledTimes(1);
  await act(async () => resolveFirst({
    ...callerEvent,
    eventId: "presenter-event-caller-send",
    sequence: 2,
  }));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));
  expect(sendMessage.mock.calls.map(([, , request]) => request.authorRole))
    .toEqual(["end_user", "human_agent"]);
  expect(sendMessage.mock.calls[0]?.[2].lastSequence).toBe(1);
  expect(sendMessage.mock.calls[1]?.[2].lastSequence).toBe(2);
});

test("retains one message identity across an ambiguous retry and reconciles by replay", async () => {
  const sendMessage = vi.fn()
    .mockRejectedValueOnce(new PresenterApiError(0, "NETWORK_UNAVAILABLE", "Connection lost."))
    .mockImplementationOnce((_callId, _authority, request) => Promise.resolve({
      ...callerEvent,
      eventId: `event-${request.messageId}`,
      sequence: 2,
      payload: { ...callerEvent.payload, messageId: request.messageId, text: request.text },
    }));
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    sendMessage,
    getEvents: vi.fn()
      .mockResolvedValueOnce({
        conversationId: call.callId,
        events: [],
        latestSequence: 0,
        nextSequence: 0,
        replayComplete: true,
      })
      .mockResolvedValueOnce({
        conversationId: call.callId,
        events: [],
        latestSequence: 0,
        nextSequence: 0,
        replayComplete: true,
      }),
  });
  const factory = kitFactory([]);
  const { result } = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: factory,
  }));

  await waitFor(() => expect(result.current.replayReady).toBe(true));
  act(() => result.current.actions.onSendTurn?.("end_user", "Retry me"));
  await waitFor(() => expect(result.current.retryPending).not.toBeNull());
  act(() => result.current.retryPending?.());
  await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));

  const first = sendMessage.mock.calls[0]?.[2];
  const second = sendMessage.mock.calls[1]?.[2];
  expect(second.messageId).toBe(first.messageId);
  expect(second.idempotencyKey).toBe(first.idempotencyKey);
});

test("disconnects active Kit ownership through StrictMode cleanup", async () => {
  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const clients: HeadlessCompanionClient[] = [];
  const factory = kitFactory([], clients);
  const wrapper = ({ children }: PropsWithChildren) => <StrictMode>{children}</StrictMode>;
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: factory,
  }), { wrapper });

  await waitFor(() => expect(view.result.current.replayReady).toBe(true));
  const disconnects = clients.map((client) => vi.spyOn(client, "disconnect"));
  view.unmount();
  expect(disconnects.some((disconnect) => disconnect.mock.calls.length > 0)).toBe(true);
});

test("controller renewal updates Kit request context without replacing the active stream client", async () => {
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockResolvedValue({ epoch: 5, leaseExpiresAt: "2026-08-29T15:00:45Z" });
  const api = access({
    claimController,
    getCurrentCall: vi.fn().mockResolvedValue(call),
  });
  const configs: ClientTransportConfig[] = [];
  const factory = kitFactory(configs);
  const view = renderHook(() => useLiveConsole({
    accessClient: api,
    kitClientFactory: factory,
    renewalMs: 20,
  }));

  await waitFor(() => expect(view.result.current.replayReady).toBe(true));
  await waitFor(() => expect(claimController.mock.calls.length).toBeGreaterThanOrEqual(2));
  const activeConfigs = configs.filter((config) => config.conversationId === call.callId);
  expect(activeConfigs).toHaveLength(1);
  expect(await activeConfigs[0]?.requestContext?.()).toEqual({
    controllerId: "presenter-tab-0001",
    controllerEpoch: 5,
  });
  view.unmount();
});

test("keeps transcript and Companion mutations disabled until replay and stream readiness", async () => {
  let resolveReplay!: (value: {
    conversationId: string;
    events: never[];
    latestSequence: number;
    nextSequence: number;
    replayComplete: boolean;
  }) => void;
  const replay = new Promise<{
    conversationId: string;
    events: never[];
    latestSequence: number;
    nextSequence: number;
    replayComplete: boolean;
  }>((resolve) => {
    resolveReplay = resolve;
  });
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    getEvents: vi.fn().mockReturnValue(replay),
  });
  const factory = kitFactory([]);
  const { result } = renderHook(() => useLiveConsole({ accessClient: api, kitClientFactory: factory }));

  await waitFor(() => expect(result.current.call?.callId).toBe(call.callId));
  expect(result.current.replayReady).toBe(false);
  expect(result.current.actions.onSendTurn).toBeUndefined();
  expect(result.current.actions.onAsk).toBeUndefined();
  expect(result.current.actions.onFeedback).toBeUndefined();

  resolveReplay({
    conversationId: call.callId,
    events: [],
    latestSequence: 0,
    nextSequence: 0,
    replayComplete: true,
  });
  await waitFor(() => expect(result.current.replayReady).toBe(true));
  expect(result.current.actions.onSendTurn).toBeTypeOf("function");
  expect(result.current.actions.onAsk).toBeTypeOf("function");
  expect(result.current.actions.onFeedback).toBeTypeOf("function");
});

test("never surfaces an untrusted Kit HTTP status phrase in the presenter notice", async () => {
  const sentinel = "projects/private/locations/us/conversations/private";
  const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const factory = (config: ClientTransportConfig) => new HeadlessCompanionClient({
    ...config,
    transport: "sse",
    eventSourceFactory: () => {
      const source: ClientEventSource = {
        close: vi.fn(),
        onerror: null,
        onmessage: null,
        onopen: null,
      };
      queueMicrotask(() => source.onopen?.(new Event("open")));
      return source;
    },
    fetch: async () => new Response("{}", { status: 409, statusText: sentinel }),
  });
  const view = renderHook(() => useLiveConsole({ accessClient: api, kitClientFactory: factory }));

  await waitFor(() => expect(view.result.current.replayReady).toBe(true));
  act(() => view.result.current.actions.onAsk?.("What should I do next?"));
  await waitFor(() => expect(view.result.current.notice).not.toBeNull());

  expect(view.result.current.notice).toBe("Inquiry request failed with HTTP 409");
  expect(view.result.current.notice).not.toContain(sentinel);
  expect(JSON.stringify(consoleError.mock.calls)).not.toContain(sentinel);
});

test("keeps the Kit factory selected at hook construction across parent rerenders", async () => {
  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const firstConfigs: ClientTransportConfig[] = [];
  const secondConfigs: ClientTransportConfig[] = [];
  const firstFactory = kitFactory(firstConfigs);
  const secondFactory = kitFactory(secondConfigs);
  const view = renderHook(
    ({ factory }) => useLiveConsole({ accessClient: api, kitClientFactory: factory }),
    { initialProps: { factory: firstFactory } },
  );

  await waitFor(() => expect(view.result.current.replayReady).toBe(true));
  view.rerender({ factory: secondFactory });
  await act(async () => Promise.resolve());

  expect(firstConfigs.some((config) => config.conversationId === call.callId)).toBe(true);
  expect(secondConfigs).toHaveLength(0);
});

test("keys replay ownership by call so an old replay cannot mark a replacement call ready", async () => {
  const secondCall = { ...call, callId: "presenter-call-0002" };
  let resolveFirstReplay!: (value: {
    conversationId: string;
    events: Array<typeof callerEvent>;
    latestSequence: number;
    nextSequence: number;
    replayComplete: boolean;
  }) => void;
  const firstReplay = new Promise<{
    conversationId: string;
    events: Array<typeof callerEvent>;
    latestSequence: number;
    nextSequence: number;
    replayComplete: boolean;
  }>((resolve) => {
    resolveFirstReplay = resolve;
  });
  const getEvents = vi.fn().mockImplementation((callId: string) => {
    if (callId === call.callId) return firstReplay;
    return Promise.resolve({
      conversationId: secondCall.callId,
      events: [],
      latestSequence: 0,
      nextSequence: 0,
      replayComplete: true,
    });
  });
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    getEvents,
    startCall: vi.fn().mockResolvedValue(secondCall),
  });
  const configs: ClientTransportConfig[] = [];
  const factory = kitFactory(configs);
  const { result } = renderHook(() => useLiveConsole({ accessClient: api, kitClientFactory: factory }));

  await waitFor(() => expect(result.current.call?.callId).toBe(call.callId));
  act(() => result.current.actions.onReset?.());
  await waitFor(() => expect(result.current.call).toBeNull());
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(result.current.call?.callId).toBe(secondCall.callId));
  await waitFor(() => expect(result.current.replayReady).toBe(true));
  expect(getEvents).toHaveBeenCalledWith(
    secondCall.callId,
    expect.anything(),
    0,
    200,
  );

  resolveFirstReplay({
    conversationId: call.callId,
    events: [{
      ...callerEvent,
      eventId: "presenter-event-stale-call",
      sequence: 99,
      payload: { ...callerEvent.payload, text: "Stale old-call transcript" },
    }],
    latestSequence: 99,
    nextSequence: 99,
    replayComplete: true,
  });
  await act(async () => Promise.resolve());
  expect(result.current.call?.callId).toBe(secondCall.callId);
  expect(result.current.chrome.latestSequence).toBe(0);
  expect(result.current.chrome.transcript).toHaveLength(0);

  const oldConfig = configs.find((config) => config.conversationId === call.callId);
  act(() => oldConfig?.onEnvelope?.(callerEvent));
  expect(result.current.chrome.transcript).toHaveLength(0);
});

test("clears a call-bound message retry before a replacement call starts", async () => {
  const secondCall = { ...call, callId: "presenter-call-0002" };
  const sendMessage = vi.fn().mockRejectedValue(
    new PresenterApiError(0, "NETWORK_UNAVAILABLE", "Connection lost."),
  );
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    getEvents: vi.fn().mockImplementation((callId: string) => Promise.resolve({
      conversationId: callId,
      events: [],
      latestSequence: 0,
      nextSequence: 0,
      replayComplete: true,
    })),
    sendMessage,
    startCall: vi.fn().mockResolvedValue(secondCall),
  });
  const factory = kitFactory([]);
  const { result } = renderHook(() => useLiveConsole({ accessClient: api, kitClientFactory: factory }));

  await waitFor(() => expect(result.current.replayReady).toBe(true));
  act(() => result.current.actions.onSendTurn?.("end_user", "Old call message"));
  await waitFor(() => expect(result.current.retryPending).not.toBeNull());
  const staleRetry = result.current.retryPending!;
  act(() => result.current.actions.onReset?.());
  await waitFor(() => expect(result.current.call).toBeNull());
  act(() => result.current.actions.onStart?.());
  await waitFor(() => expect(result.current.call?.callId).toBe(secondCall.callId));
  expect(result.current.retryPending).toBeNull();
  act(() => staleRetry());
  await act(async () => Promise.resolve());
  expect(sendMessage).toHaveBeenCalledTimes(1);
});

test("replays an EVENT_REPLAY_GAP and retries the same message identity with the advanced cursor", async () => {
  const recoveredEvent = {
    ...callerEvent,
    eventId: "presenter-event-recovered",
    sequence: 2,
    payload: {
      ...callerEvent.payload,
      messageId: "presenter-message-recovered",
      text: "A message from another tab",
    },
  };
  const sendMessage = vi.fn()
    .mockRejectedValueOnce(new PresenterApiError(
      409,
      "EVENT_REPLAY_GAP",
      "Replay before sending another message.",
    ))
    .mockImplementationOnce((_callId, _authority, request) => Promise.resolve({
      ...callerEvent,
      eventId: "presenter-event-retried",
      sequence: 3,
      payload: {
        ...callerEvent.payload,
        messageId: request.messageId,
        text: request.text,
      },
    }));
  const getEvents = vi.fn()
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [callerEvent],
      latestSequence: 1,
      nextSequence: 1,
      replayComplete: true,
    })
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [recoveredEvent],
      latestSequence: 2,
      nextSequence: 2,
      replayComplete: true,
    });
  const api = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    getEvents,
    sendMessage,
  });
  const factory = kitFactory([]);
  const { result } = renderHook(() => useLiveConsole({ accessClient: api, kitClientFactory: factory }));

  await waitFor(() => expect(result.current.replayReady).toBe(true));
  act(() => result.current.actions.onSendTurn?.("human_agent", "Retry after replay"));
  await waitFor(() => expect(result.current.retryPending).not.toBeNull());
  act(() => result.current.retryPending?.());
  await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));

  const first = sendMessage.mock.calls[0]?.[2];
  const second = sendMessage.mock.calls[1]?.[2];
  expect(second.messageId).toBe(first.messageId);
  expect(second.idempotencyKey).toBe(first.idempotencyKey);
  expect(second.lastSequence).toBe(2);
});

test.each(["suggestion-1", undefined])("stages replies without sending and preserves only real suggestion identity (%s)", async (suggestionId) => {
  const backend = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const configs: ClientTransportConfig[] = [];
  const clients: HeadlessCompanionClient[] = [];
  const { result } = renderHook(() => useLiveConsole({ accessClient: backend, kitClientFactory: kitFactory(configs, clients) }));
  await waitFor(() => expect(result.current.replayReady).toBe(true));
  act(() => result.current.actions.onUseReply?.(suggestionId, "A suggested answer"));
  expect(result.current.actions.replyDraft?.text).toBe("A suggested answer");
  expect(backend.sendMessage).not.toHaveBeenCalled();
  const feedback = vi.spyOn(result.current.client, "markSuggestionUsed").mockResolvedValue(undefined);
  act(() => result.current.actions.onSendTurn?.("human_agent", "My edited answer"));
  await waitFor(() => expect(backend.sendMessage).toHaveBeenCalledOnce());
  expect(vi.mocked(backend.sendMessage).mock.calls[0]![2]).toMatchObject({ text: "My edited answer", authorRole: "human_agent" });
  if (suggestionId) await waitFor(() => expect(feedback).toHaveBeenCalledWith(suggestionId, "My edited answer"));
  else expect(feedback).not.toHaveBeenCalled();
  expect(result.current.actions.replyDraft).toBeUndefined();
});

test("summary failure reaches the native callback and leaves a visible retry notice", async () => {
  const backend = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const { result } = renderHook(() => useLiveConsole({ accessClient: backend, kitClientFactory: kitFactory([]) }));
  await waitFor(() => expect(result.current.replayReady).toBe(true));
  vi.spyOn(result.current.client, "generateSummary").mockRejectedValue(new Error("Summary unavailable"));
  await act(async () => {
    await expect(result.current.actions.onGenerateSummary?.()).rejects.toThrow("Summary unavailable");
  });
  expect(result.current.notice).toBe("Summary unavailable");
  expect(result.current.retryPending).not.toBeNull();
});

test("502 known provider failure after save shows the failure in chrome transcript without treating it as delivered", async () => {
  const sentMessageId = "message_502_test";
  const savedCallerTurn = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "event-saved-human-message",
    conversationId: call.callId,
    sequence: 2,
    occurredAt: "2026-08-29T15:00:02Z",
    kind: "message.upsert",
    payload: {
      type: "human_message" as const,
      messageId: sentMessageId,
      authorRole: "human_agent" as const,
      text: "Failed turn",
    },
  };
  const deliveryFailureEvent = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "event-delivery-failure",
    conversationId: call.callId,
    sequence: 3,
    occurredAt: "2026-08-29T15:00:03Z",
    kind: "host.delivery_failure",
    payload: {
      type: "host_delivery_failure" as const,
      messageId: sentMessageId,
      failureStatus: 502,
      failureCode: "PROVIDER_MESSAGE_FAILED",
    },
  };
  const sendMessage = vi.fn().mockImplementation(() => {
    return Promise.reject(new PresenterApiError(502, "PROVIDER_MESSAGE_FAILED", "The message could not be delivered."));
  });
  const getEvents = vi.fn()
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [callerEvent],
      latestSequence: 1,
      nextSequence: 1,
      replayComplete: true,
    })
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [callerEvent, savedCallerTurn, deliveryFailureEvent],
      latestSequence: 3,
      nextSequence: 3,
      replayComplete: true,
    });
  const backend = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    sendMessage,
    getEvents,
  });
  const { result } = renderHook(() => useLiveConsole({ accessClient: backend, kitClientFactory: kitFactory([]) }));
  await waitFor(() => expect(result.current.replayReady).toBe(true));

  act(() => result.current.actions.onSendTurn?.("human_agent", "Failed turn"));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledOnce());

  await waitFor(() => expect(result.current.notice).toBe("The message could not be delivered."));
  expect(result.current.retryPending).toBeNull();
  const failedTurn = result.current.chrome.transcript.find((t) => t.text === "Failed turn");
  expect(failedTurn).toBeDefined();
  expect(failedTurn?.deliveryFailed).toBe(true);
});

test("503 unknown outcome retries with the same message ID", async () => {
  let callCount = 0;
  const sendMessage = vi.fn().mockImplementation((_callId, _authority, request) => {
    callCount += 1;
    if (callCount === 1) {
      return Promise.reject(new PresenterApiError(503, "PROVIDER_MESSAGE_OUTCOME_UNKNOWN", "Provider timed out."));
    }
    return Promise.resolve({
      ...callerEvent,
      eventId: `event-${request.messageId}`,
      sequence: 2,
      payload: { ...callerEvent.payload, messageId: request.messageId, text: request.text },
    });
  });
  const backend = access({
    getCurrentCall: vi.fn().mockResolvedValue(call),
    sendMessage,
  });
  const { result } = renderHook(() => useLiveConsole({ accessClient: backend, kitClientFactory: kitFactory([]) }));
  await waitFor(() => expect(result.current.replayReady).toBe(true));

  act(() => result.current.actions.onSendTurn?.("human_agent", "Retried turn"));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));

  const firstCall = sendMessage.mock.calls[0]?.[2];
  const secondCall = sendMessage.mock.calls[1]?.[2];
  expect(firstCall.messageId).toBe(secondCall.messageId);
  expect(firstCall.idempotencyKey).toBe(secondCall.idempotencyKey);
  expect(result.current.notice).toBeNull();
});

test("post-call keeps summary generation and feedback available while disabling live turns", async () => {
  const summaryEvent = {
    schemaVersion: "companion_event_v1" as const,
    eventId: "presenter-event-summary",
    conversationId: call.callId,
    sequence: 2,
    occurredAt: "2026-08-29T15:05:00Z",
    kind: "companion.surface.upsert",
    payload: {
      type: "summary" as const,
      summaryId: "sum-0001",
      sections: {
        issue: "Customer questions on coverage.",
        resolution: "Explained policy benefits.",
      },
    },
  };
  const getEvents = vi.fn()
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [callerEvent],
      latestSequence: 1,
      nextSequence: 1,
      replayComplete: true,
    })
    .mockResolvedValueOnce({
      conversationId: call.callId,
      events: [summaryEvent],
      latestSequence: 2,
      nextSequence: 2,
      replayComplete: true,
    });
  const backend = access({
    getCurrentCall: vi.fn().mockResolvedValue({ ...call, state: "complete" }),
    getEvents,
  });
  const clients: HeadlessCompanionClient[] = [];
  const { result } = renderHook(() => useLiveConsole({ accessClient: backend, kitClientFactory: kitFactory([], clients) }));
  await waitFor(() => expect(result.current.summaryAuthority).toBe(true));
  expect(result.current.replayReady).toBe(false);

  // Live actions disabled
  expect(result.current.actions.onSendTurn).toBeUndefined();
  expect(result.current.actions.onAsk).toBeUndefined();
  expect(result.current.actions.onUseReply).toBeUndefined();
  expect(result.current.actions.onDecideGate).toBeUndefined();

  // Summary and feedback enabled
  expect(result.current.actions.onGenerateSummary).toBeDefined();
  expect(result.current.actions.onFeedback).toBeDefined();

  const generateSummarySpy = vi.spyOn(result.current.client, "generateSummary").mockResolvedValue(undefined);
  const submitFeedbackSpy = vi.spyOn(result.current.client, "submitFeedback").mockResolvedValue(undefined);

  await act(async () => {
    await result.current.actions.onGenerateSummary?.();
  });

  expect(generateSummarySpy).toHaveBeenCalledOnce();
  await waitFor(() => expect(result.current.assist.summary).toBeDefined());
  expect(result.current.assist.summary?.issue).toBe("Customer questions on coverage.");

  act(() => {
    result.current.actions.onFeedback?.("sum-0001", "HELPFUL");
  });
  expect(submitFeedbackSpy).toHaveBeenCalledWith("sum-0001", "HELPFUL", undefined);
});

test("hydrates /api/v1/translation, POSTs toggleTranslation, and derives scripted callerTurns from /api/v1/demo", async () => {
  const fetchSpy = vi.spyOn(window, "fetch").mockImplementation(async (input, init) => {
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
            description: "Member",
            scenarios: [
              {
                id: "rx",
                title: "Rx decline",
                opening: "Hola, mi tarjeta HSA fue rechazada.",
                details: ["Necesito desbloquearla hoy."],
              },
            ],
          },
        ],
        examplePrompts: [],
      });
    }
    if (url.startsWith("/api/v1/translation?callId=")) {
      return Response.json({
        callId: call.callId,
        enabled: false,
        customerLanguage: "es-US",
      });
    }
    if (url === "/api/v1/translation" && init?.method === "POST") {
      return Response.json({
        callId: call.callId,
        enabled: true,
        customerLanguage: "es-US",
      });
    }
    return Response.json({});
  });

  const api = access({ getCurrentCall: vi.fn().mockResolvedValue(call) });
  const { result } = renderHook(() =>
    useLiveConsole({ accessClient: api, kitClientFactory: kitFactory([]) }),
  );

  await waitFor(() => {
    expect(result.current.replayReady).toBe(true);
    expect(result.current.callerTurns).toEqual([
      { index: 0, text: "Hola, mi tarjeta HSA fue rechazada." },
      { index: 1, text: "Necesito desbloquearla hoy." },
    ]);
    expect(fetchSpy).toHaveBeenCalledWith(
      `/api/v1/translation?callId=${encodeURIComponent(call.callId)}`,
      expect.objectContaining({ method: "GET", credentials: "include" }),
    );
  });

  act(() => {
    result.current.toggleTranslation?.(true);
  });
  expect(result.current.translationActive).toBe(true);

  await waitFor(() => {
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/v1/translation",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        body: JSON.stringify({
          call_id: call.callId,
          enabled: true,
          customer_language: "es-US",
        }),
      }),
    );
  });

  fetchSpy.mockRestore();
});
