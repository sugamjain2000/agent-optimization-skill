import { beforeEach, describe, expect, it, vi } from "vitest";

import { PCM_FRAME_BYTES, decodePeerPcmFrame } from "./pcm";
import {
  VOICE_SOCKET_REPLACEMENT_MS,
  VoiceMediaConnection,
  type MediaSocketLike,
  type VoiceConnectionEvent,
} from "./VoiceMediaConnection";
import type {
  VoiceResourceEvent,
  VoiceResourcePort,
} from "./VoiceMediaResources";
import { VoicePlaybackBlockedError } from "./VoiceMediaResources";

class FakeResources implements VoiceResourcePort {
  closed = false;
  closeCount = 0;
  muted = true;
  mutedValues: boolean[] = [];
  frameListener: ((frame: ArrayBuffer) => void) | null = null;
  events = new Set<(event: VoiceResourceEvent) => void>();
  played: ArrayBuffer[] = [];
  resetCount = 0;

  async close() {
    this.closeCount += 1;
    this.closed = true;
  }
  onEvent(listener: (event: VoiceResourceEvent) => void) {
    this.events.add(listener);
    return () => this.events.delete(listener);
  }
  playPeerFrame(frame: ArrayBuffer) {
    decodePeerPcmFrame(frame);
    this.played.push(frame);
  }
  resetPlayback() {
    this.resetCount += 1;
  }
  async resumePlayback() {}
  setFrameListener(listener: ((frame: ArrayBuffer) => void) | null) {
    this.frameListener = listener;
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
  serverClose(code: number) {
    const closeHandler = this.onclose;
    this.readyState = WebSocket.CLOSED;
    closeHandler?.({ code } as CloseEvent);
  }
}

function ready() {
  return JSON.stringify({
    callId: "call-one",
    frameDurationMs: 20,
    generation: 2,
    muted: true,
    peerConnection: "live",
    role: "caller",
    sampleRateHertz: 16_000,
    schemaVersion: "media_protocol_v1",
    type: "ready",
  });
}

describe("VoiceMediaConnection", () => {
  beforeEach(() => vi.useFakeTimers());

  it("handshakes, waits for call.active, then publishes exact PCM and peer playback", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });

    connection.connect();
    socket.open();
    expect(JSON.parse(socket.sent[0] as string)).toMatchObject({
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      lastSequence: 9,
      type: "hello",
    });
    socket.message(ready());
    expect(resources.muted).toBe(true);
    socket.message(JSON.stringify({
      callId: "call-one",
      generation: 2,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    }));
    expect(resources.muted).toBe(false);

    const frame = new ArrayBuffer(PCM_FRAME_BYTES);
    new Uint8Array(frame)[0] = 0x01;
    resources.frameListener?.(frame);
    expect(socket.sent.at(-1)).toBe(frame);
    socket.message(frame);
    expect(resources.played).toEqual([frame]);
    expect(events).toContainEqual({ type: "live" });
  });

  it("treats duplicate active notifications as one idempotent transition", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: event => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });

    connection.connect();
    socket.open();
    socket.message(ready());
    connection.markCallActive();
    connection.markCallActive();
    socket.message(JSON.stringify({
      callId: "call-one",
      generation: 2,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    }));

    expect(events.filter(event => event.type === "live")).toHaveLength(1);
    expect(resources.mutedValues.filter(muted => !muted)).toHaveLength(1);
  });

  it("replaces instead of dropping when browser backpressure reaches 64 KiB", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());
    connection.markCallActive();
    socket.bufferedAmount = 64 * 1_024;
    const sentBefore = socket.sent.length;

    const frame = new ArrayBuffer(PCM_FRAME_BYTES);
    new Uint8Array(frame)[0] = 0x01;
    resources.frameListener?.(frame);

    expect(socket.sent).toHaveLength(sentBefore);
    expect(resources.muted).toBe(true);
    expect(events).toContainEqual({ reason: "backpressure", type: "replace" });
  });

  it("uses idle pings and replaces after two consecutive missing pongs", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      now: () => Date.now(),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());

    vi.advanceTimersByTime(45_000);

    expect(events).toContainEqual({ reason: "liveness", type: "replace" });
    expect(resources.muted).toBe(true);
  });

  it("replaces a healthy socket before the 60-minute service timeout", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      now: () => 0,
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());

    vi.advanceTimersByTime(VOICE_SOCKET_REPLACEMENT_MS);

    expect(events).toContainEqual({ reason: "timeout", type: "replace" });
    expect(resources.muted).toBe(true);
    expect(socket.close).toHaveBeenCalledWith(1000);
  });

  it("fails closed on malformed controls and cleans every local resource", async () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message("{malformed");

    expect(events).toContainEqual({
      message: "The audio connection used an incompatible message.",
      retryable: false,
      type: "error",
    });
    await connection.close({ closeResources: true });
    expect(resources.closed).toBe(true);
    expect(resources.frameListener).toBeNull();
    expect(socket.close).toHaveBeenCalled();
  });

  it("emits one mute transition and blocks frames while the real track is muted", () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: () => undefined,
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());
    connection.markCallActive();
    const sentBeforeMute = socket.sent.length;

    connection.setMuted(true);
    connection.setMuted(true);
    const frame = new ArrayBuffer(PCM_FRAME_BYTES);
    new Uint8Array(frame)[0] = 0x01;
    resources.frameListener?.(frame);

    const muteControls = socket.sent
      .slice(sentBeforeMute)
      .filter((value): value is string => typeof value === "string")
      .map((value) => JSON.parse(value) as { muted?: boolean; type?: string })
      .filter((value) => value.type === "mute.set" && value.muted === true);
    expect(muteControls).toHaveLength(1);
    expect(socket.sent).not.toContain(frame);
    expect(resources.muted).toBe(true);

    connection.setMuted(false);
    resources.frameListener?.(frame);
    expect(socket.sent).toContain(frame);
    expect(resources.muted).toBe(false);
  });

  it("turns an unexpected server close into explicit reconnect without leaving listeners active", async () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());
    connection.markCallActive();

    socket.serverClose(1006);

    expect(resources.muted).toBe(true);
    expect(events).toContainEqual({
      message: "The audio connection was interrupted. Reconnect audio to continue.",
      retryable: true,
      type: "error",
    });
    await connection.close({ closeResources: true });
    expect(resources.closed).toBe(true);
    expect(resources.frameListener).toBeNull();
    expect(resources.events.size).toBe(0);
  });

  it("fails closed on malformed binary peer audio", async () => {
    const resources = new FakeResources();
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());
    socket.message(Uint8Array.from([0x02, 0, 0]).buffer);

    await vi.waitFor(() =>
      expect(events).toContainEqual({
        message: "The audio connection used an incompatible message.",
        retryable: false,
        type: "error",
      }),
    );
    expect(resources.muted).toBe(true);
    expect(socket.close).toHaveBeenCalled();
  });

  it("keeps the socket live and surfaces local playback blocking", async () => {
    const resources = new FakeResources();
    resources.playPeerFrame = () => {
      throw new VoicePlaybackBlockedError();
    };
    const socket = new FakeSocket();
    const events: VoiceConnectionEvent[] = [];
    const connection = new VoiceMediaConnection({
      callId: "call-one",
      clientVersion: "frozen-release",
      controllerEpoch: 3,
      controllerId: "controller-one",
      createSocket: () => socket,
      lastSequence: 9,
      mediaSessionId: "0123456789abcdef",
      onEvent: (event) => events.push(event),
      pageUrl: new URL("https://pilot.example/t/acme/i/instance-1/caller/call-one"),
      resources,
      role: "caller",
    });
    connection.connect();
    socket.open();
    socket.message(ready());
    const frame = new ArrayBuffer(PCM_FRAME_BYTES);
    new Uint8Array(frame)[0] = 0x01;
    socket.message(frame);

    await vi.waitFor(() =>
      expect(events).toContainEqual({ type: "playback.blocked" }),
    );
    expect(socket.close).not.toHaveBeenCalled();
  });
});
