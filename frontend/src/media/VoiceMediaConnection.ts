import { PCM_FRAME_BYTES, PCM_HEADER } from "./pcm";
import {
  createMediaSocketUrl,
  decodeServerControl,
  mediaHello,
  mediaMute,
  mediaPing,
  type MediaConnection,
  type MediaRole,
  type MediaTranscript,
} from "./protocol";
import {
  VoicePlaybackBlockedError,
  type VoiceResourcePort,
} from "./VoiceMediaResources";

const SOCKET_BACKPRESSURE_BYTES = 64 * 1_024;
const LIVENESS_INTERVAL_MS = 15_000;
const SOCKET_REPLACEMENT_MS = 55 * 60 * 1_000;

export interface MediaSocketLike {
  binaryType: BinaryType;
  readonly bufferedAmount: number;
  readonly readyState: number;
  onclose: ((event: CloseEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent<unknown>) => void) | null;
  onopen: ((event: Event) => void) | null;
  close(code?: number, reason?: string): void;
  send(value: string | ArrayBuffer): void;
}

export type VoiceConnectionEvent =
  | { type: "connecting" }
  | { generation: number; peerConnection: MediaConnection; type: "ready" }
  | { type: "live" }
  | { connection: MediaConnection; muted: boolean; role: MediaRole; type: "peer.state" }
  | { transcript: MediaTranscript; type: "transcript" }
  | { message: string; type: "degraded" }
  | { type: "playback.blocked" }
  | { message: string; retryable: boolean; type: "error" }
  | { reason: "backpressure" | "device" | "liveness" | "timeout"; type: "replace" }
  | { state: "complete" | "expired" | "failed"; type: "terminal" };

interface VoiceMediaConnectionOptions {
  callId: string;
  clientVersion: string;
  controllerEpoch: number;
  controllerId: string;
  createSocket?: (url: string) => MediaSocketLike;
  lastSequence: number;
  mediaSessionId: string;
  now?: () => number;
  onEvent: (event: VoiceConnectionEvent) => void;
  pageUrl?: URL;
  resources: VoiceResourcePort;
  role: MediaRole;
}

function browserSocket(url: string): MediaSocketLike {
  return new WebSocket(url);
}

function closeMessage(code: number): { message: string; retryable: boolean } {
  switch (code) {
    case 4401:
      return { message: "Your participant session expired. Return to the portal.", retryable: false };
    case 4403:
    case 4404:
      return { message: "This browser is not authorized for that audio connection.", retryable: false };
    case 4409:
      return { message: "Audio is already open in the controlling tab.", retryable: false };
    case 4413:
      return { message: "Refresh this page before reconnecting audio.", retryable: false };
    case 4429:
      return { message: "Audio is temporarily limited. Wait, then reconnect.", retryable: true };
    default:
      return { message: "The audio connection was interrupted. Reconnect audio to continue.", retryable: true };
  }
}

export class VoiceMediaConnection {
  private readonly options: VoiceMediaConnectionOptions;
  private readonly createSocket: (url: string) => MediaSocketLike;
  private readonly now: () => number;
  private socket: MediaSocketLike | null = null;
  private generation: number | null = null;
  private live = false;
  private paused = false;
  private userMuted = false;
  private intentionalClose = false;
  private replacementSignaled = false;
  private livenessTimer: ReturnType<typeof setInterval> | null = null;
  private replacementTimer: ReturnType<typeof setTimeout> | null = null;
  private lastOutboundAt = 0;
  private waitingForPong = false;
  private missedPongs = 0;
  private removeResourceListener: (() => void) | null = null;

  constructor(options: VoiceMediaConnectionOptions) {
    this.options = options;
    this.createSocket = options.createSocket ?? browserSocket;
    this.now = options.now ?? Date.now;
  }

  connect(): void {
    if (this.socket || this.options.resources.closed) return;
    this.intentionalClose = false;
    this.replacementSignaled = false;
    this.options.resources.setMuted(true);
    this.options.resources.resetPlayback();
    this.removeResourceListener = this.options.resources.onEvent((event) => {
      if (event.type === "device.lost") {
        this.options.onEvent({
          message: "The microphone disconnected. Reconnect it, then reconnect audio.",
          retryable: true,
          type: "error",
        });
        this.replace("device");
      } else if (event.type === "playback.shed") {
        this.options.onEvent({
          message: "Audio fell behind and skipped older speech to return live.",
          type: "degraded",
        });
      }
    });
    let socket: MediaSocketLike;
    try {
      socket = this.createSocket(
        createMediaSocketUrl(this.options.callId, this.options.pageUrl),
      );
    } catch (error) {
      this.protocolFailure(
        error instanceof Error ? error.message : "Audio could not be opened.",
      );
      return;
    }
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    this.options.onEvent({ type: "connecting" });
    socket.onopen = () => {
      this.sendJson(
        mediaHello({
          clientVersion: this.options.clientVersion,
          controllerEpoch: this.options.controllerEpoch,
          controllerId: this.options.controllerId,
          lastSequence: this.options.lastSequence,
          mediaSessionId: this.options.mediaSessionId,
        }),
      );
    };
    socket.onmessage = (event) => {
      void this.handleMessage(event.data);
    };
    socket.onerror = () => undefined;
    socket.onclose = (event) => {
      this.clearLiveness();
      this.clearReplacementTimer();
      this.clearSocketHandlers();
      this.pauseLocal();
      if (!this.intentionalClose && !this.replacementSignaled) {
        const result = closeMessage(event.code);
        this.options.onEvent({ ...result, type: "error" });
      }
    };
  }

  markCallActive(): void {
    if (this.live && !this.paused) return;
    this.live = true;
    this.paused = false;
    if (this.generation !== null) this.activateLocalMedia();
  }

  pauseForReconnect(): void {
    this.paused = true;
    this.pauseLocal();
  }

  resumeAfterReconnect(): void {
    this.paused = false;
    if (this.live && this.generation !== null) this.activateLocalMedia();
  }

  setMuted(muted: boolean): void {
    if (this.userMuted === muted) return;
    this.userMuted = muted;
    if (!this.live || this.paused || this.generation === null) {
      this.options.resources.setMuted(true);
      return;
    }
    this.options.resources.setMuted(muted);
    this.sendJson(mediaMute(this.options.callId, this.generation, muted));
  }

  async resumePlayback(): Promise<void> {
    await this.options.resources.resumePlayback();
  }

  async close({ closeResources }: { closeResources: boolean }): Promise<void> {
    this.intentionalClose = true;
    this.pauseLocal();
    this.removeResourceListener?.();
    this.removeResourceListener = null;
    this.options.resources.setFrameListener(null);
    this.clearLiveness();
    this.clearReplacementTimer();
    const socket = this.socket;
    this.clearSocketHandlers();
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000);
    if (closeResources) await this.options.resources.close();
  }

  private async handleMessage(value: unknown): Promise<void> {
    if (value instanceof Blob) {
      await this.handleBinary(await value.arrayBuffer());
      return;
    }
    if (value instanceof ArrayBuffer) {
      await this.handleBinary(value);
      return;
    }
    if (typeof value !== "string") {
      this.protocolFailure("The audio connection used an incompatible message.");
      return;
    }
    let control;
    try {
      control = decodeServerControl(value);
    } catch {
      this.protocolFailure("The audio connection used an incompatible message.");
      return;
    }
    if (control.callId !== this.options.callId) {
      this.protocolFailure("The audio connection used an incompatible message.");
      return;
    }
    if (control.type === "call.terminal") {
      this.options.onEvent({ state: control.state, type: "terminal" });
      void this.close({ closeResources: true });
      return;
    }
    if (this.generation !== null && control.generation !== this.generation) {
      this.protocolFailure("The audio connection used an incompatible message.");
      return;
    }
    if (control.type === "ready") {
      if (control.role !== this.options.role) {
        this.protocolFailure("The audio connection used an incompatible message.");
        return;
      }
      this.generation = control.generation;
      this.userMuted = false;
      this.options.resources.setFrameListener((frame) => this.publishFrame(frame));
      this.startLiveness();
      this.startReplacementTimer();
      this.options.onEvent({
        generation: control.generation,
        peerConnection: control.peerConnection,
        type: "ready",
      });
      if (this.live && !this.paused) this.activateLocalMedia();
      return;
    }
    if (control.type === "call.active") {
      this.markCallActive();
      return;
    }
    if (control.type === "peer.state") {
      this.options.onEvent({
        connection: control.connection,
        muted: control.muted,
        role: control.role,
        type: "peer.state",
      });
      return;
    }
    if (
      control.type === "transcript.interim" ||
      control.type === "transcript.provisional-final"
    ) {
      this.options.onEvent({ transcript: control, type: "transcript" });
      return;
    }
    if (control.type === "pong") {
      this.waitingForPong = false;
      this.missedPongs = 0;
      return;
    }
    if (control.type === "media.degraded") {
      this.options.onEvent({ message: "Audio quality is temporarily degraded.", type: "degraded" });
      return;
    }
    if (control.type === "error") {
      this.options.onEvent({
        message: control.message,
        retryable: control.retryable,
        type: "error",
      });
      return;
    }
    this.protocolFailure("The audio connection used an incompatible message.");
  }

  private async handleBinary(frame: ArrayBuffer): Promise<void> {
    try {
      this.options.resources.playPeerFrame(frame);
    } catch (error) {
      if (error instanceof VoicePlaybackBlockedError) {
        this.options.onEvent({ type: "playback.blocked" });
        return;
      }
      this.protocolFailure("The audio connection used an incompatible message.");
    }
  }

  private activateLocalMedia(): void {
    if (this.generation === null || this.paused) return;
    this.options.resources.setMuted(this.userMuted);
    this.sendJson(mediaMute(this.options.callId, this.generation, this.userMuted));
    this.options.onEvent({ type: "live" });
  }

  private publishFrame(frame: ArrayBuffer): void {
    const socket = this.socket;
    if (
      !socket ||
      socket.readyState !== WebSocket.OPEN ||
      !this.live ||
      this.paused ||
      this.userMuted
    ) {
      return;
    }
    const bytes = new Uint8Array(frame);
    if (bytes.byteLength !== PCM_FRAME_BYTES || bytes[0] !== PCM_HEADER) {
      this.protocolFailure("The browser produced an incompatible audio frame.");
      return;
    }
    if (socket.bufferedAmount >= SOCKET_BACKPRESSURE_BYTES) {
      this.replace("backpressure");
      return;
    }
    socket.send(frame);
    this.lastOutboundAt = this.now();
  }

  private sendJson(value: object): void {
    const socket = this.socket;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    socket.send(JSON.stringify(value));
    this.lastOutboundAt = this.now();
  }

  private startLiveness(): void {
    this.clearLiveness();
    this.lastOutboundAt = this.now();
    this.livenessTimer = setInterval(() => {
      if (this.now() - this.lastOutboundAt < LIVENESS_INTERVAL_MS) return;
      if (this.waitingForPong) {
        this.missedPongs += 1;
        if (this.missedPongs >= 2) {
          this.replace("liveness");
          return;
        }
      }
      if (this.generation !== null) {
        this.sendJson(mediaPing(this.options.callId, this.generation));
        this.waitingForPong = true;
      }
    }, LIVENESS_INTERVAL_MS);
  }

  private clearLiveness(): void {
    if (this.livenessTimer !== null) clearInterval(this.livenessTimer);
    this.livenessTimer = null;
    this.waitingForPong = false;
    this.missedPongs = 0;
  }

  private startReplacementTimer(): void {
    this.clearReplacementTimer();
    this.replacementTimer = setTimeout(
      () => this.replace("timeout"),
      SOCKET_REPLACEMENT_MS,
    );
  }

  private clearReplacementTimer(): void {
    if (this.replacementTimer !== null) clearTimeout(this.replacementTimer);
    this.replacementTimer = null;
  }

  private replace(reason: "backpressure" | "device" | "liveness" | "timeout"): void {
    if (this.replacementSignaled) return;
    this.replacementSignaled = true;
    this.pauseLocal();
    this.clearLiveness();
    this.clearReplacementTimer();
    this.options.resources.setFrameListener(null);
    const socket = this.socket;
    this.clearSocketHandlers();
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000);
    this.options.onEvent({ reason, type: "replace" });
  }

  private pauseLocal(): void {
    this.options.resources.setMuted(true);
    this.options.resources.resetPlayback();
  }

  private protocolFailure(message: string): void {
    this.options.onEvent({ message, retryable: false, type: "error" });
    this.intentionalClose = true;
    this.pauseLocal();
    this.clearLiveness();
    this.clearReplacementTimer();
    this.options.resources.setFrameListener(null);
    const socket = this.socket;
    this.clearSocketHandlers();
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000);
  }

  private clearSocketHandlers(): void {
    if (this.socket) {
      this.socket.onopen = null;
      this.socket.onmessage = null;
      this.socket.onerror = null;
      this.socket.onclose = null;
    }
    this.socket = null;
  }
}

export const VOICE_SOCKET_REPLACEMENT_MS = SOCKET_REPLACEMENT_MS;
