import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  VoiceMediaResources,
  VoicePermissionError,
  VoicePlaybackBlockedError,
  type VoiceMediaEnvironment,
  type VoiceResourceEvent,
} from "./VoiceMediaResources";
import { encodePcmFrame } from "./pcm";

class FakeTrack {
  enabled = true;
  stop = vi.fn();
  private endedListener: (() => void) | null = null;

  addEventListener(_type: string, listener: EventListenerOrEventListenerObject) {
    this.endedListener =
      typeof listener === "function" ? () => listener(new Event("ended")) : null;
  }

  removeEventListener(_type: string, _listener: EventListenerOrEventListenerObject) {
    this.endedListener = null;
  }

  end() {
    this.endedListener?.();
  }
}

class FakeAudioNode {
  connect = vi.fn((destination: AudioNode) => destination);
  disconnect = vi.fn();
}

class FakeWorkletNode extends FakeAudioNode {
  port = {
    onmessage: null as ((event: MessageEvent<unknown>) => void) | null,
    postMessage: vi.fn(),
  };
}

interface FakeHarness {
  capture: FakeWorkletNode;
  context: {
    audioWorklet: { addModule: ReturnType<typeof vi.fn> };
    close: ReturnType<typeof vi.fn>;
    createGain: ReturnType<typeof vi.fn>;
    createMediaStreamSource: ReturnType<typeof vi.fn>;
    destination: AudioNode;
    resume: ReturnType<typeof vi.fn>;
    sampleRate: number;
    state: AudioContextState;
  };
  environment: VoiceMediaEnvironment;
  gain: FakeAudioNode & { gain: { value: number } };
  getUserMedia: ReturnType<typeof vi.fn>;
  playback: FakeWorkletNode;
  source: FakeAudioNode;
  stream: MediaStream;
  track: FakeTrack;
}

function createHarness(): FakeHarness {
  const track = new FakeTrack();
  const stream = {
    getAudioTracks: () => [track as unknown as MediaStreamTrack],
    getTracks: () => [track as unknown as MediaStreamTrack],
  } as MediaStream;
  const capture = new FakeWorkletNode();
  const playback = new FakeWorkletNode();
  const source = new FakeAudioNode();
  const gain = Object.assign(new FakeAudioNode(), { gain: { value: 1 } });
  const context = {
    audioWorklet: { addModule: vi.fn(async () => undefined) },
    close: vi.fn(async () => undefined),
    createGain: vi.fn(() => gain as unknown as GainNode),
    createMediaStreamSource: vi.fn(() => source as unknown as MediaStreamAudioSourceNode),
    destination: new FakeAudioNode() as unknown as AudioNode,
    resume: vi.fn(async () => undefined),
    sampleRate: 48_000,
    state: "running" as AudioContextState,
  };
  const getUserMedia = vi.fn(async () => stream);
  let worklet = 0;
  const environment: VoiceMediaEnvironment = {
    createAudioContext: () => context as unknown as AudioContext,
    createWorkletNode: () => (worklet++ === 0 ? capture : playback) as unknown as AudioWorkletNode,
    getUserMedia,
  };
  return {
    capture,
    context,
    environment,
    gain,
    getUserMedia,
    playback,
    source,
    stream,
    track,
  };
}

describe("VoiceMediaResources", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("closes the partial AudioContext when a static worklet fails before permission", async () => {
    const harness = createHarness();
    harness.context.audioWorklet.addModule.mockRejectedValueOnce(
      new Error("worklet unavailable"),
    );

    await expect(VoiceMediaResources.prepare(harness.environment)).rejects.toThrow(
      "worklet unavailable",
    );

    expect(harness.getUserMedia).not.toHaveBeenCalled();
    expect(harness.context.close).toHaveBeenCalledTimes(1);
  });

  it("closes the partial context after permission denial", async () => {
    const harness = createHarness();
    harness.getUserMedia.mockRejectedValueOnce(
      new DOMException("denied", "NotAllowedError"),
    );

    await expect(VoiceMediaResources.prepare(harness.environment)).rejects.toBeInstanceOf(
      VoicePermissionError,
    );
    expect(harness.context.close).toHaveBeenCalledTimes(1);
  });

  it("stops every partially acquired track when no microphone track exists", async () => {
    const harness = createHarness();
    harness.getUserMedia.mockResolvedValueOnce(
      {
        getAudioTracks: () => [],
        getTracks: () => [harness.track as unknown as MediaStreamTrack],
      } as unknown as MediaStream,
    );

    await expect(VoiceMediaResources.prepare(harness.environment)).rejects.toThrow(
      "No microphone was found.",
    );

    expect(harness.track.stop).toHaveBeenCalledTimes(1);
    expect(harness.context.close).toHaveBeenCalledTimes(1);
  });

  it("propagates mute to the actual track and capture worklet", async () => {
    const harness = createHarness();
    const resources = await VoiceMediaResources.prepare(harness.environment);

    resources.setMuted(false);
    expect(harness.track.enabled).toBe(true);
    expect(harness.capture.port.postMessage).toHaveBeenLastCalledWith({
      muted: false,
      type: "capture.muted",
    });

    resources.setMuted(true);
    expect(harness.track.enabled).toBe(false);
    expect(harness.capture.port.postMessage).toHaveBeenLastCalledWith({
      muted: true,
      type: "capture.muted",
    });
  });

  it("closes tracks, nodes, listeners, and AudioContext exactly once", async () => {
    const harness = createHarness();
    const resources = await VoiceMediaResources.prepare(harness.environment);
    const events: VoiceResourceEvent[] = [];
    resources.onEvent((event) => events.push(event));
    resources.setMuted(false);
    harness.track.end();
    expect(events).toEqual([{ type: "device.lost" }]);

    await resources.close();
    await resources.close();

    expect(resources.closed).toBe(true);
    expect(resources.muted).toBe(true);
    expect(harness.track.enabled).toBe(false);
    expect(harness.track.stop).toHaveBeenCalledTimes(1);
    expect(harness.source.disconnect).toHaveBeenCalledTimes(1);
    expect(harness.capture.disconnect).toHaveBeenCalledTimes(1);
    expect(harness.playback.disconnect).toHaveBeenCalledTimes(1);
    expect(harness.gain.disconnect).toHaveBeenCalledTimes(1);
    expect(harness.capture.port.onmessage).toBeNull();
    expect(harness.playback.port.onmessage).toBeNull();
    expect(harness.context.close).toHaveBeenCalledTimes(1);
    harness.track.end();
    expect(events).toHaveLength(1);
  });

  it("surfaces a playback resume that remains blocked", async () => {
    const harness = createHarness();
    const resources = await VoiceMediaResources.prepare(harness.environment);
    harness.context.state = "suspended";

    await expect(resources.resumePlayback()).rejects.toBeInstanceOf(
      VoicePlaybackBlockedError,
    );
  });

  it("normalizes a rejected playback resume into visible blocked state", async () => {
    const harness = createHarness();
    const resources = await VoiceMediaResources.prepare(harness.environment);
    harness.context.state = "suspended";
    harness.context.resume.mockRejectedValueOnce(new DOMException("blocked", "NotAllowedError"));

    await expect(resources.resumePlayback()).rejects.toBeInstanceOf(
      VoicePlaybackBlockedError,
    );
  });

  it("surfaces output suspension before accepting more peer audio", async () => {
    const harness = createHarness();
    const resources = await VoiceMediaResources.prepare(harness.environment);
    harness.context.state = "suspended";

    expect(() =>
      resources.playPeerFrame(encodePcmFrame(new Float32Array(320))),
    ).toThrow(VoicePlaybackBlockedError);
    expect(harness.playback.port.postMessage).not.toHaveBeenCalledWith(
      expect.objectContaining({ type: "playback.frame" }),
      expect.anything(),
    );
  });

  it("loads capture and playback worklets via Blob object URLs and revokes them immediately", async () => {
    const createSpy = vi.spyOn(URL, "createObjectURL");
    const revokeSpy = vi.spyOn(URL, "revokeObjectURL");
    const harness = createHarness();

    await VoiceMediaResources.prepare(harness.environment);

    expect(createSpy).toHaveBeenCalledTimes(2);
    expect(revokeSpy).toHaveBeenCalledTimes(2);
    for (const [arg] of harness.context.audioWorklet.addModule.mock.calls) {
      expect(String(arg)).toMatch(/^blob:/);
    }
  });
});
