import { decodePeerPcmFrame } from "./pcm";
import {
  addWorkletModule,
  CAPTURE_WORKLET_SOURCE,
  captureWorkletUrl,
  PLAYBACK_WORKLET_SOURCE,
  playbackWorkletUrl,
} from "./workletAssets";

const VOICE_MEDIA_CONSTRAINTS: MediaStreamConstraints = {
  audio: {
    autoGainControl: false,
    channelCount: 1,
    echoCancellation: true,
    noiseSuppression: false,
  },
};

export class VoicePermissionError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "VoicePermissionError";
  }
}

export class VoicePlaybackBlockedError extends Error {
  constructor() {
    super("Audio playback is blocked. Select Enable audio to continue.");
    this.name = "VoicePlaybackBlockedError";
  }
}

export type VoiceResourceEvent =
  | { type: "device.lost" }
  | { type: "playback.started"; bufferMs: number }
  | { type: "playback.underrun" }
  | { type: "playback.shed"; shedMilliseconds: number };

export interface VoiceResourcePort {
  readonly closed: boolean;
  readonly muted: boolean;
  close(): Promise<void>;
  onEvent(listener: (event: VoiceResourceEvent) => void): () => void;
  playPeerFrame(frame: ArrayBuffer): void;
  resetPlayback(): void;
  resumePlayback(): Promise<void>;
  setFrameListener(listener: ((frame: ArrayBuffer) => void) | null): void;
  setMuted(muted: boolean): void;
}

export interface VoiceMediaEnvironment {
  createAudioContext(): AudioContext;
  createWorkletNode(context: AudioContext, name: string): AudioWorkletNode;
  getUserMedia(constraints: MediaStreamConstraints): Promise<MediaStream>;
}

function browserEnvironment(): VoiceMediaEnvironment {
  return {
    createAudioContext: () => new AudioContext(),
    createWorkletNode: (context, name) => new AudioWorkletNode(context, name),
    getUserMedia: (constraints) => navigator.mediaDevices.getUserMedia(constraints),
  };
}

export class VoiceMediaResources implements VoiceResourcePort {
  private readonly context: AudioContext;
  private readonly stream: MediaStream;
  private readonly captureNode: AudioWorkletNode;
  private readonly playbackNode: AudioWorkletNode;
  private readonly captureSource: MediaStreamAudioSourceNode;
  private readonly silentGain: GainNode;
  private listeners = new Set<(event: VoiceResourceEvent) => void>();
  private frameListener: ((frame: ArrayBuffer) => void) | null = null;
  private deviceEnded: (() => void) | null = null;
  closed = false;
  muted = true;

  private constructor({
    captureNode,
    captureSource,
    context,
    playbackNode,
    silentGain,
    stream,
  }: {
    captureNode: AudioWorkletNode;
    captureSource: MediaStreamAudioSourceNode;
    context: AudioContext;
    playbackNode: AudioWorkletNode;
    silentGain: GainNode;
    stream: MediaStream;
  }) {
    this.captureNode = captureNode;
    this.captureSource = captureSource;
    this.context = context;
    this.playbackNode = playbackNode;
    this.silentGain = silentGain;
    this.stream = stream;
    this.captureNode.port.onmessage = (event: MessageEvent<unknown>) => {
      const value = event.data;
      if (
        !this.closed &&
        !this.muted &&
        typeof value === "object" &&
        value !== null &&
        "type" in value &&
        value.type === "pcm.frame" &&
        "frame" in value &&
        value.frame instanceof ArrayBuffer
      ) {
        this.frameListener?.(value.frame);
      }
    };
    this.playbackNode.port.onmessage = (event: MessageEvent<unknown>) => {
      const value = event.data;
      if (typeof value !== "object" || value === null || !("type" in value)) return;
      if (
        value.type === "playback.start" &&
        "bufferMs" in value &&
        typeof value.bufferMs === "number"
      ) {
        this.emit({ bufferMs: value.bufferMs, type: "playback.started" });
      } else if (value.type === "playback.underrun") {
        this.emit({ type: "playback.underrun" });
      } else if (
        value.type === "playback.shed" &&
        "shedMilliseconds" in value &&
        typeof value.shedMilliseconds === "number"
      ) {
        this.emit({
          shedMilliseconds: value.shedMilliseconds,
          type: "playback.shed",
        });
      }
    };
    const track = this.stream.getAudioTracks()[0];
    if (track) {
      this.deviceEnded = () => this.emit({ type: "device.lost" });
      track.addEventListener("ended", this.deviceEnded);
    }
  }

  static async prepare(
    environment: VoiceMediaEnvironment = browserEnvironment(),
  ): Promise<VoiceMediaResources> {
    const context = environment.createAudioContext();
    let stream: MediaStream | null = null;
    try {
      if (context.state === "suspended") await context.resume();
      if (context.state !== "running") throw new VoicePlaybackBlockedError();
      await Promise.all([
        addWorkletModule(context.audioWorklet, CAPTURE_WORKLET_SOURCE, captureWorkletUrl),
        addWorkletModule(context.audioWorklet, PLAYBACK_WORKLET_SOURCE, playbackWorkletUrl),
      ]);
      stream = await environment.getUserMedia(VOICE_MEDIA_CONSTRAINTS);
      const track = stream.getAudioTracks()[0];
      if (!track) throw new VoicePermissionError("No microphone was found.");
      track.enabled = false;
      const captureSource = context.createMediaStreamSource(stream);
      const captureNode = environment.createWorkletNode(context, "pilot-capture-v1");
      const playbackNode = environment.createWorkletNode(context, "pilot-playback-v1");
      const silentGain = context.createGain();
      silentGain.gain.value = 0;
      captureSource.connect(captureNode);
      captureNode.connect(silentGain).connect(context.destination);
      playbackNode.connect(context.destination);
      captureNode.port.postMessage({ muted: true, type: "capture.muted" });
      return new VoiceMediaResources({
        captureNode,
        captureSource,
        context,
        playbackNode,
        silentGain,
        stream,
      });
    } catch (error) {
      stream?.getTracks().forEach((track) => track.stop());
      await context.close().catch(() => undefined);
      if (error instanceof VoicePlaybackBlockedError || error instanceof VoicePermissionError) {
        throw error;
      }
      const name = error instanceof DOMException ? error.name : "";
      if (["NotAllowedError", "NotFoundError", "NotReadableError"].includes(name)) {
        throw new VoicePermissionError(
          name === "NotFoundError"
            ? "No microphone was found. Connect one, then try again."
            : "Microphone access is required for a voice call. Allow access, then try again.",
          { cause: error },
        );
      }
      throw error;
    }
  }

  onEvent(listener: (event: VoiceResourceEvent) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  setFrameListener(listener: ((frame: ArrayBuffer) => void) | null): void {
    this.frameListener = listener;
  }

  setMuted(muted: boolean): void {
    if (this.closed) return;
    this.muted = muted;
    for (const track of this.stream.getAudioTracks()) track.enabled = !muted;
    this.captureNode.port.postMessage({ muted, type: "capture.muted" });
  }

  playPeerFrame(frame: ArrayBuffer): void {
    if (this.closed) return;
    if (this.context.state !== "running") throw new VoicePlaybackBlockedError();
    const pcm = decodePeerPcmFrame(frame);
    const samples = Float32Array.from(pcm, (value) => value / 32_768);
    this.playbackNode.port.postMessage(
      { samples, type: "playback.frame" },
      [samples.buffer],
    );
  }

  resetPlayback(): void {
    if (!this.closed) this.playbackNode.port.postMessage({ type: "playback.clear" });
  }

  async resumePlayback(): Promise<void> {
    if (this.closed) throw new Error("Voice media is closed.");
    if (this.context.state === "suspended") {
      try {
        await this.context.resume();
      } catch {
        throw new VoicePlaybackBlockedError();
      }
    }
    if (this.context.state !== "running") throw new VoicePlaybackBlockedError();
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.setMuted(true);
    this.closed = true;
    this.frameListener = null;
    this.playbackNode.port.postMessage({ type: "playback.clear" });
    const track = this.stream.getAudioTracks()[0];
    if (track && this.deviceEnded) track.removeEventListener("ended", this.deviceEnded);
    for (const item of this.stream.getTracks()) item.stop();
    this.captureNode.port.onmessage = null;
    this.playbackNode.port.onmessage = null;
    this.captureSource.disconnect();
    this.captureNode.disconnect();
    this.playbackNode.disconnect();
    this.silentGain.disconnect();
    this.listeners.clear();
    await this.context.close().catch(() => undefined);
  }

  private emit(event: VoiceResourceEvent): void {
    for (const listener of this.listeners) listener(event);
  }
}

export function preflightVoiceMedia(): Promise<VoiceMediaResources> {
  return VoiceMediaResources.prepare();
}
