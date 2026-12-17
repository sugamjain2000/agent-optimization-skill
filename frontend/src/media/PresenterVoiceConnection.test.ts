import { beforeEach, describe, expect, it, vi } from "vitest";

import { PCM_FRAME_BYTES } from "./pcm";
import {
  PresenterVoiceConnection,
  type PresenterVoiceConnectionEvent,
} from "./PresenterVoiceConnection";
import type { MediaSocketLike } from "./VoiceMediaConnection";
import type { VoiceResourceEvent, VoiceResourcePort } from "./VoiceMediaResources";

class FakeResources implements VoiceResourcePort {
  closed = false;
  closeCount = 0;
  frameListener: ((frame: ArrayBuffer) => void) | null = null;
  frameListenerValues: Array<((frame: ArrayBuffer) => void) | null> = [];
  muted = true;
  mutedValues: boolean[] = [];
  listeners = new Set<(event: VoiceResourceEvent) => void>();

  async close() {
    this.closeCount += 1;
    this.closed = true;
  }
  onEvent(listener: (event: VoiceResourceEvent) => void) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
  playPeerFrame(_frame: ArrayBuffer) {
    throw new Error("presenter audio must never be played back");
  }
  resetPlayback() {}
  async resumePlayback() {}
  setFrameListener(listener: ((frame: ArrayBuffer) => void) | null) {
    this.frameListener = listener;
    this.frameListenerValues.push(listener);
  }
  setMuted(muted: boolean) {
    this.muted = muted;
    this.mutedValues.push(muted);
  }
}

class FakeSocket implements MediaSocketLike {
  binaryType: BinaryType = "blob";
  bufferedAmount = 0;
  readyState: number = WebSocket.CONNECTING;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent<unknown>) => void) | null = null;
  onopen: ((event: Event) => void) | null = null;
  sent: (string | ArrayBuffer)[] = [];
  close = vi.fn(() => {
    this.readyState = WebSocket.CLOSED;
  });
  send(value: string | ArrayBuffer) {
    this.sent.push(value);
  }
  open() {
    this.readyState = WebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }
  message(value: unknown) {
    this.onmessage?.(new MessageEvent("message", { data: value }));
  }
  serverClose(code = 1011) {
    const handler = this.onclose;
    this.readyState = WebSocket.CLOSED;
    handler?.({ code } as CloseEvent);
  }
}

function ready(role: "caller" | "agent", generation: number) {
  return JSON.stringify({
    callId: "call-one",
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

function speakState(
  generation: number,
  routeSequence: number,
  activeRole: "caller" | "agent" | null,
) {
  return JSON.stringify({
    activeRole,
    callId: "call-one",
    generation,
    routeSequence,
    schemaVersion: "media_protocol_v1",
    type: "presenter.speak.state",
  });
}

function setup() {
  const resources = new FakeResources();
  const sockets = { caller: new FakeSocket(), agent: new FakeSocket() };
  const urls: string[] = [];
  const events: PresenterVoiceConnectionEvent[] = [];
  const connection = new PresenterVoiceConnection({
    callId: "call-one",
    clientVersion: "test",
    controllerEpoch: 3,
    controllerId: "presenter-controller",
    createSocket: (url) => {
      urls.push(url);
      return url.endsWith("/caller") ? sockets.caller : sockets.agent;
    },
    lastSequence: 4,
    mediaSessionId: "shared-media-session",
    onEvent: (event) => events.push(event),
    pageUrl: new URL("https://demo.example/console"),
    resources,
  });
  connection.connect();
  sockets.caller.open();
  sockets.agent.open();
  return { connection, events, resources, sockets, urls };
}

describe("PresenterVoiceConnection", () => {
  beforeEach(() => vi.useFakeTimers());

  it("opens two purpose-separated legs with one role-free hello and waits for both", () => {
    const { connection, events, resources, sockets, urls } = setup();

    expect(urls).toEqual([
      "wss://demo.example/api/demo/presenter/calls/call-one/media/caller",
      "wss://demo.example/api/demo/presenter/calls/call-one/media/agent",
    ]);
    for (const socket of Object.values(sockets)) {
      const hello = JSON.parse(socket.sent[0] as string) as Record<string, unknown>;
      expect(hello).toMatchObject({
        controllerEpoch: 3,
        controllerId: "presenter-controller",
        mediaSessionId: "shared-media-session",
        type: "hello",
      });
      expect(hello).not.toHaveProperty("role");
    }

    connection.markCallActive();
    sockets.caller.message(ready("caller", 10));
    expect(events).not.toContainEqual({ type: "ready" });
    expect(resources.frameListener).not.toBeNull();
    sockets.agent.message(ready("agent", 11));
    expect(events).toContainEqual({ type: "ready" });
    expect(resources.muted).toBe(true);
  });

  it("routes frames only after both legs ACK the selected role and mutes immediately on release", () => {
    const { connection, resources, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    connection.markCallActive();

    expect(connection.beginSpeak("caller")).toBe(true);
    expect(connection.endSpeak("agent")).toBe(false);
    expect(resources.muted).toBe(true);
    const set = JSON.parse(sockets.caller.sent.at(-1) as string);
    expect(set).toMatchObject({ active: true, generation: 10, routeSequence: 1 });
    sockets.caller.message(speakState(10, 1, "caller"));
    expect(resources.muted).toBe(true);
    sockets.agent.message(speakState(11, 1, "caller"));
    expect(resources.muted).toBe(false);
    expect(resources.frameListener).not.toBeNull();

    const frame = new ArrayBuffer(PCM_FRAME_BYTES);
    new Uint8Array(frame)[0] = 0x01;
    const agentCount = sockets.agent.sent.length;
    resources.frameListener?.(frame);
    expect(sockets.caller.sent.at(-1)).toBe(frame);
    expect(sockets.agent.sent).toHaveLength(agentCount);

    connection.endSpeak("caller");
    expect(resources.muted).toBe(true);
    expect(resources.frameListener).not.toBeNull();
    expect(JSON.parse(sockets.caller.sent.at(-1) as string)).toMatchObject({
      active: false,
      routeSequence: 2,
    });
    expect(resources.frameListenerValues.filter(Boolean)).toHaveLength(1);
  });

  it("uses WebSocket call.active as the PTT activation truth", () => {
    const { connection, events, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    expect(connection.beginSpeak("caller")).toBe(false);

    sockets.caller.message(JSON.stringify({
      callId: "call-one",
      generation: 10,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    }));

    expect(events).toContainEqual({ type: "ready" });
    expect(connection.beginSpeak("caller")).toBe(true);
  });

  it("ignores stale ACKs and honors a same-sequence server forced-null immediately", () => {
    const { connection, resources, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    connection.markCallActive();
    connection.beginSpeak("caller");
    connection.endSpeak("caller");
    sockets.caller.message(speakState(10, 2, null));
    sockets.agent.message(speakState(11, 2, null));
    connection.beginSpeak("agent");

    sockets.caller.message(speakState(10, 1, "caller"));
    sockets.agent.message(speakState(11, 1, "caller"));
    expect(resources.muted).toBe(true);
    sockets.caller.message(speakState(10, 3, "agent"));
    sockets.agent.message(speakState(11, 3, "agent"));
    expect(resources.muted).toBe(false);

    sockets.caller.message(speakState(10, 1, null));
    expect(resources.muted).toBe(false);

    sockets.caller.message(speakState(10, 3, null));
    expect(resources.muted).toBe(true);

    sockets.agent.message(speakState(11, 8, null));
    connection.beginSpeak("caller");
    expect(JSON.parse(sockets.caller.sent.at(-1) as string)).toMatchObject({
      active: true,
      routeSequence: 9,
    });
  });

  it("preserves desiredRole when sliding directly from Caller to Agent before the release ACK arrives", () => {
    const { connection, events, resources, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    connection.markCallActive();

    // 1. Latch Caller (sequence 1)
    expect(connection.beginSpeak("caller")).toBe(true);
    sockets.caller.message(speakState(10, 1, "caller"));
    sockets.agent.message(speakState(11, 1, "caller"));
    expect(resources.muted).toBe(false);

    // 2. Slide directly from Caller to Agent: endSpeak("caller") (seq 2) + beginSpeak("agent") (seq 3)
    expect(connection.endSpeak("caller")).toBe(true);
    expect(connection.beginSpeak("agent")).toBe(true);

    // 3. Server's release ACK for sequence 2 arrives while sequence 3 ("agent") is in flight
    sockets.caller.message(speakState(10, 2, null));
    sockets.agent.message(speakState(11, 2, null));

    // 4. Server's activation ACK for sequence 3 ("agent") arrives and unmutes the Agent leg
    sockets.caller.message(speakState(10, 3, "agent"));
    sockets.agent.message(speakState(11, 3, "agent"));
    expect(resources.muted).toBe(false);
    expect(events.at(-1)).toEqual({ role: "agent", type: "speak.state" });
  });

  it("fails both legs together on binary loopback or one-leg failure", async () => {
    const first = setup();
    first.sockets.caller.message(new ArrayBuffer(PCM_FRAME_BYTES));
    expect(first.resources.muted).toBe(true);
    expect(first.sockets.caller.close).toHaveBeenCalled();
    expect(first.sockets.agent.close).toHaveBeenCalled();
    expect(first.events).toContainEqual(expect.objectContaining({ retryable: false, type: "error" }));

    const second = setup();
    second.sockets.agent.serverClose();
    expect(second.sockets.caller.close).toHaveBeenCalled();
    expect(second.events).toContainEqual(expect.objectContaining({ retryable: true, type: "replace" }));
    await second.connection.close({ closeResources: true });
    await second.connection.close({ closeResources: true });
    expect(second.resources.closeCount).toBe(1);
  });

  it("replaces both idle legs when either stops acknowledging liveness", () => {
    const { events, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));

    vi.advanceTimersByTime(45_000);

    expect(sockets.caller.close).toHaveBeenCalled();
    expect(sockets.agent.close).toHaveBeenCalled();
    expect(events).toContainEqual(expect.objectContaining({
      reason: "socket",
      type: "replace",
    }));
  });

  it("treats stale-authority close codes as fatal and releases the microphone", async () => {
    const { events, resources, sockets } = setup();
    sockets.caller.serverClose(4409);
    await Promise.resolve();

    expect(sockets.agent.close).toHaveBeenCalled();
    expect(resources.closeCount).toBe(1);
    expect(events).toContainEqual({
      message: "This tab no longer controls the presenter session.",
      retryable: false,
      type: "error",
    });
  });

  it("fails both legs when handshake or routing ACK deadlines expire", () => {
    const handshake = setup();
    handshake.sockets.caller.message(ready("caller", 10));
    vi.advanceTimersByTime(5_000);
    expect(handshake.events).toContainEqual(expect.objectContaining({ type: "replace" }));
    expect(handshake.sockets.agent.close).toHaveBeenCalled();

    const routing = setup();
    routing.sockets.caller.message(ready("caller", 10));
    routing.sockets.agent.message(ready("agent", 11));
    routing.connection.markCallActive();
    routing.connection.beginSpeak("caller");
    routing.sockets.caller.message(speakState(10, 1, "caller"));
    vi.advanceTimersByTime(3_000);
    expect(routing.resources.muted).toBe(true);
    expect(routing.events).toContainEqual(expect.objectContaining({ type: "replace" }));
    expect(routing.sockets.caller.close).toHaveBeenCalled();
    expect(routing.sockets.agent.close).toHaveBeenCalled();
  });

  it("ignores paired-only status controls without enabling playback", () => {
    const { events, resources, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    sockets.caller.message(JSON.stringify({
      callId: "call-one",
      connection: "live",
      generation: 11,
      muted: true,
      role: "agent",
      schemaVersion: "media_protocol_v1",
      type: "peer.state",
    }));

    expect(events).not.toContainEqual(expect.objectContaining({ type: "error" }));
    expect(resources.muted).toBe(true);
  });

  it("fails closed when a route ACK crosses media generations", () => {
    const { events, resources, sockets } = setup();
    sockets.caller.message(ready("caller", 10));
    sockets.agent.message(ready("agent", 11));
    sockets.caller.message(speakState(9, 1, "caller"));

    expect(resources.muted).toBe(true);
    expect(sockets.agent.close).toHaveBeenCalled();
    expect(events).toContainEqual(expect.objectContaining({ retryable: false, type: "error" }));
  });
});

it("forwards each speaker's transcript only from its own current media leg", () => {
  const { events, sockets } = setup();
  sockets.caller.message(ready("caller", 10));
  sockets.agent.message(ready("agent", 11));
  const transcript = {
    type: "transcript.interim", callId: "call-one", generation: 10,
    role: "caller", text: "I need help", transcriptId: "voice-one", schemaVersion: "media_protocol_v1",
  };
  sockets.caller.message(JSON.stringify(transcript));
  expect(events).toContainEqual({ type: "transcript", transcript });
  const agent = { ...transcript, generation: 11, role: "agent", text: "I can help", transcriptId: "voice-two" };
  sockets.agent.message(JSON.stringify(agent));
  expect(events).toContainEqual({ type: "transcript", transcript: agent });
  sockets.caller.message(JSON.stringify({ ...transcript, role: "agent" }));
  expect(events.filter(event => event.type === "transcript")).toHaveLength(2);
  expect(events).toContainEqual(expect.objectContaining({ type: "error", retryable: false }));
});

it.each([{ callId: "another-call" }, { generation: 9 }])("rejects a transcript outside the call or generation: %j", (override) => {
  const { events, sockets } = setup();
  sockets.caller.message(ready("caller", 10));
  sockets.caller.message(JSON.stringify({
    type: "transcript.interim", callId: "call-one", generation: 10, role: "caller",
    text: "Old audio", transcriptId: "voice-old", schemaVersion: "media_protocol_v1", ...override,
  }));
  expect(events.some(event => event.type === "transcript")).toBe(false);
  expect(events).toContainEqual(expect.objectContaining({ type: "error", retryable: false }));
});

it("agent mute cancels a pending route, survives late ACKs, and leaves caller speech available", () => {
  const { connection, resources, sockets } = setup();
  sockets.caller.message(ready("caller", 10));
  sockets.agent.message(ready("agent", 11));
  connection.markCallActive();
  connection.beginSpeak("agent");
  connection.setAgentMuted(true);
  sockets.caller.message(speakState(10, 1, "agent"));
  sockets.agent.message(speakState(11, 1, "agent"));
  expect(resources.muted).toBe(true);
  expect(connection.beginSpeak("agent")).toBe(false);
  expect(connection.beginSpeak("caller")).toBe(true);
  sockets.caller.message(speakState(10, 3, "caller"));
  sockets.agent.message(speakState(11, 3, "caller"));
  expect(resources.muted).toBe(false);
  connection.setAgentMuted(true);
  expect(resources.muted).toBe(false);
  connection.endSpeak("caller");
  connection.setAgentMuted(false);
  expect(resources.muted).toBe(true);
  expect(connection.beginSpeak("agent")).toBe(true);
});

it("treats WebSocket close 4404 as a non-retryable terminal error and closes resources", () => {
  const { events, resources, sockets } = setup();
  sockets.caller.serverClose(4404);

  expect(resources.closed).toBe(true);
  expect(events).toContainEqual(
    expect.objectContaining({
      type: "error",
      retryable: false,
      message: "This conversation is no longer open, so its microphone closed.",
    }),
  );
  expect(events.some((event) => event.type === "replace")).toBe(false);
});

it("ignores late null route ACK from a superseded release during a straight caller-to-agent switch", () => {
  const { connection, resources, sockets } = setup();
  sockets.caller.message(ready("caller", 10));
  sockets.agent.message(ready("agent", 11));
  connection.markCallActive();

  // Route 1: Caller live
  expect(connection.beginSpeak("caller")).toBe(true);
  sockets.caller.message(speakState(10, 1, "caller"));
  sockets.agent.message(speakState(11, 1, "caller"));
  expect(resources.muted).toBe(false);

  // Straight switch: release caller (seq 2) then immediately request agent (seq 3)
  expect(connection.endSpeak("caller")).toBe(true);
  expect(connection.beginSpeak("agent")).toBe(true);

  // Late null ACK for seq 2 arrives after seq 3 was requested — must NOT cancel desiredRole="agent"
  sockets.caller.message(speakState(10, 2, null));
  sockets.agent.message(speakState(11, 2, null));

  // Seq 3 ACKs arrive -> Agent becomes live cleanly
  sockets.caller.message(speakState(10, 3, "agent"));
  sockets.agent.message(speakState(11, 3, "agent"));
  expect(resources.muted).toBe(false);
});
