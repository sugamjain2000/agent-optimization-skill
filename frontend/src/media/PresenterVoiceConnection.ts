import { PCM_FRAME_BYTES, PCM_HEADER } from "./pcm";
import {
  createPresenterMediaSocketUrl,
  decodePresenterServerControl,
  presenterSpeakSet,
} from "./presenterVoiceProtocol";
import { mediaHello, mediaPing, type MediaConnection, type MediaRole, type MediaTranscript } from "./protocol";
import type { MediaSocketLike } from "./VoiceMediaConnection";
import type { VoiceResourcePort } from "./VoiceMediaResources";

const ROLES: readonly MediaRole[] = ["caller", "agent"];
const SOCKET_BACKPRESSURE_BYTES = 64 * 1_024;
const LIVENESS_INTERVAL_MS = 15_000;
const SOCKET_REPLACEMENT_MS = 55 * 60 * 1_000;
const HANDSHAKE_DEADLINE_MS = 5_000;
const ROUTE_ACK_DEADLINE_MS = 3_000;

export type PresenterLegState = MediaConnection;

export type PresenterVoiceConnectionEvent =
  | { role: MediaRole; state: PresenterLegState; type: "leg.state" }
  | { type: "ready" }
  | { type: "transcript"; transcript: MediaTranscript }
  | { role: MediaRole | null; type: "speak.state" }
  | { message: string; retryable: boolean; type: "error" }
  | { reason: "backpressure" | "device" | "socket"; retryable: true; type: "replace" }
  | { state: "complete" | "expired" | "failed"; type: "terminal" };

export interface PresenterVoiceConnectionOptions {
  callId: string;
  clientVersion: string;
  controllerEpoch: number;
  controllerId: string;
  createSocket?: (url: string) => MediaSocketLike;
  lastSequence: number;
  mediaSessionId: string;
  onEvent: (event: PresenterVoiceConnectionEvent) => void;
  pageUrl?: URL;
  resources: VoiceResourcePort;
}

interface Leg {
  generation: number | null;
  missedPongs: number;
  socket: MediaSocketLike | null;
  waitingForPong: boolean;
}

function browserSocket(url: string): MediaSocketLike {
  return new WebSocket(url);
}

export class PresenterVoiceConnection {
  private readonly options: PresenterVoiceConnectionOptions;
  private readonly createSocket: (url: string) => MediaSocketLike;
  private readonly legs: Record<MediaRole, Leg> = {
    caller: { generation: null, missedPongs: 0, socket: null, waitingForPong: false },
    agent: { generation: null, missedPongs: 0, socket: null, waitingForPong: false },
  };
  private readonly acknowledgements = new Map<MediaRole, {
    activeRole: MediaRole | null;
    routeSequence: number;
  }>();
  private callActive = false;
  private agentMuted = false;
  private desiredRole: MediaRole | null = null;
  private routedRole: MediaRole | null = null;
  private routeSequence = 0;
  private maxObservedRouteSequence = 0;
  private failed = false;
  private resourcesClosed = false;
  private removeResourceListener: (() => void) | null = null;
  private livenessTimer: ReturnType<typeof setInterval> | null = null;
  private replacementTimer: ReturnType<typeof setTimeout> | null = null;
  private handshakeTimer: ReturnType<typeof setTimeout> | null = null;
  private routeAckTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: PresenterVoiceConnectionOptions) {
    this.options = options;
    this.createSocket = options.createSocket ?? browserSocket;
  }

  connect(): void {
    if (this.failed || this.options.resources.closed || this.anySocket()) return;
    this.muteImmediately();
    this.options.resources.setFrameListener((frame) => this.publishFrame(frame));
    this.removeResourceListener = this.options.resources.onEvent((event) => {
      if (event.type === "device.lost") {
        this.replace("device", "The microphone disconnected. Reconnect it, then reconnect voice.");
      }
    });
    for (const role of ROLES) {
      if (this.failed) break;
      this.openLeg(role);
    }
    if (!this.failed) {
      this.handshakeTimer = setTimeout(() => {
        this.replace("socket", "Presenter audio did not become ready. Reconnect both legs.");
      }, HANDSHAKE_DEADLINE_MS);
    }
  }

  markCallActive(): void {
    this.callActive = true;
    this.emitReadyIfComplete();
  }

  pauseForReconnect(): void {
    this.callActive = false;
    this.release(false);
  }

  setAgentMuted(muted: boolean): void {
    this.agentMuted = muted;
    if (muted && (this.desiredRole === "agent" || this.routedRole === "agent")) {
      this.release(true);
      this.options.onEvent({ role: null, type: "speak.state" });
    }
  }

  beginSpeak(role: MediaRole): boolean {
    if (role === "agent" && this.agentMuted) return false;
    if (!this.canSpeak() || this.desiredRole !== null || this.routedRole !== null) return false;
    this.muteImmediately();
    this.desiredRole = role;
    const routeSequence = this.nextRouteSequence();
    if (routeSequence === null) return false;
    this.routeSequence = routeSequence;
    this.acknowledgements.clear();
    const leg = this.legs[role];
    if (leg.generation === null) return false;
    this.sendJson(role, presenterSpeakSet(
      this.options.callId,
      leg.generation,
      this.routeSequence,
      true,
    ));
    this.startRouteAckDeadline();
    return true;
  }

  endSpeak(role: MediaRole): boolean {
    if (this.desiredRole !== role && this.routedRole !== role) return false;
    this.release(true);
    return true;
  }

  async close({ closeResources }: { closeResources: boolean }): Promise<void> {
    this.failed = true;
    this.muteImmediately();
    this.options.resources.setFrameListener(null);
    this.removeResourceListener?.();
    this.removeResourceListener = null;
    this.clearTimers();
    for (const role of ROLES) this.closeLeg(role, 1000);
    if (closeResources && !this.resourcesClosed) {
      this.resourcesClosed = true;
      await this.options.resources.close();
    }
  }

  private openLeg(role: MediaRole): void {
    let socket: MediaSocketLike;
    try {
      socket = this.createSocket(createPresenterMediaSocketUrl(
        this.options.callId,
        role,
        this.options.pageUrl,
      ));
    } catch (error) {
      this.protocolFailure(error instanceof Error ? error.message : "Voice could not be opened.");
      return;
    }
    socket.binaryType = "arraybuffer";
    this.legs[role].socket = socket;
    this.options.onEvent({ role, state: "connecting", type: "leg.state" });
    socket.onopen = () => {
      this.sendJson(role, mediaHello({
        clientVersion: this.options.clientVersion,
        controllerEpoch: this.options.controllerEpoch,
        controllerId: this.options.controllerId,
        lastSequence: this.options.lastSequence,
        mediaSessionId: this.options.mediaSessionId,
      }));
    };
    socket.onmessage = (event) => this.handleMessage(role, event.data);
    socket.onerror = () => undefined;
    socket.onclose = (event) => {
      if (!this.failed) {
        const failure = socketClose(event.code);
        if (failure.retryable) {
          this.replace("socket", failure.message);
        } else {
          this.protocolFailure(failure.message);
        }
      }
    };
  }

  private handleMessage(role: MediaRole, value: unknown): void {
    if (this.failed) return;
    if (value instanceof Blob || value instanceof ArrayBuffer || typeof value !== "string") {
      this.protocolFailure("Presenter voice received unexpected playback audio.");
      return;
    }
    let control: ReturnType<typeof decodePresenterServerControl>;
    try {
      control = decodePresenterServerControl(value);
    } catch {
      this.protocolFailure("The presenter audio connection used an incompatible message.");
      return;
    }
    if (control.callId !== this.options.callId) {
      this.protocolFailure("The presenter audio connection used an incompatible message.");
      return;
    }
    if (control.type === "call.terminal") {
      this.options.onEvent({ state: control.state, type: "terminal" });
      void this.close({ closeResources: true });
      return;
    }
    const generation = this.legs[role].generation;
    if (control.type === "ready") {
      if (control.role !== role || generation !== null) {
        this.protocolFailure("The presenter audio connection used an incompatible message.");
        return;
      }
      this.legs[role].generation = control.generation;
      this.options.onEvent({ role, state: "live", type: "leg.state" });
      this.emitReadyIfComplete();
      if (ROLES.every((item) => this.legs[item].generation !== null)) {
        if (this.handshakeTimer !== null) clearTimeout(this.handshakeTimer);
        this.handshakeTimer = null;
        this.startTimers();
      }
      return;
    }
    // Presenter has no peer playback. Transcript controls belong to the
    // emitting leg and must pass the same ownership checks as routing ACKs.
    if (control.type === "peer.state") return;
    if (generation === null || control.generation !== generation) {
      this.protocolFailure("The presenter audio connection used an incompatible message.");
      return;
    }
    if (control.type === "transcript.interim" || control.type === "transcript.provisional-final") {
      if (control.role !== role) {
        this.protocolFailure("The presenter transcript used an incompatible speaker.");
        return;
      }
      this.options.onEvent({ type: "transcript", transcript: control });
      return;
    }
    if (control.type === "presenter.speak.state") {
      if (control.routeSequence < this.maxObservedRouteSequence) return;
      this.maxObservedRouteSequence = Math.max(
        this.maxObservedRouteSequence,
        control.routeSequence,
      );
      if (control.activeRole === null && control.routeSequence >= this.routeSequence) {
        // The server may force the route closed at the last client sequence.
        // Silence is safe immediately; activation still waits for both legs.
        this.muteImmediately();
        if (this.desiredRole !== null) this.acknowledgements.clear();
        this.desiredRole = null;
        this.options.onEvent({ role: null, type: "speak.state" });
      }
      if (control.routeSequence !== this.routeSequence) return;
      this.acknowledgements.set(role, {
        activeRole: control.activeRole,
        routeSequence: control.routeSequence,
      });
      this.applyAcknowledgedRoute();
      return;
    }
    if (control.type === "call.active") {
      this.markCallActive();
      return;
    }
    if (control.type === "error") {
      if (control.retryable) {
        this.replace("socket", control.message);
      } else {
        this.protocolFailure(control.message);
      }
      return;
    }
    if (control.type === "pong") {
      this.legs[role].waitingForPong = false;
      this.legs[role].missedPongs = 0;
      return;
    }
    if (control.type === "media.degraded") return;
    this.protocolFailure("The presenter audio connection used an incompatible message.");
  }

  private emitReadyIfComplete(): void {
    if (
      this.callActive
      && ROLES.every((role) => this.legs[role].generation !== null)
    ) {
      this.options.onEvent({ type: "ready" });
    }
  }

  private canSpeak(): boolean {
    return !this.failed
      && this.callActive
      && ROLES.every((role) => {
        const leg = this.legs[role];
        return leg.generation !== null && leg.socket?.readyState === WebSocket.OPEN;
      });
  }

  private applyAcknowledgedRoute(): void {
    const acknowledgements = ROLES.map((role) => this.acknowledgements.get(role));
    if (acknowledgements.some((value) => value === undefined)) return;
    if (acknowledgements.some((value) =>
      value?.routeSequence !== this.routeSequence || value.activeRole !== this.desiredRole)) return;
    this.routedRole = this.desiredRole;
    this.clearRouteAckDeadline();
    if (this.routedRole === null) {
      this.muteImmediately();
    } else {
      this.options.resources.setMuted(false);
    }
    this.options.onEvent({ role: this.routedRole, type: "speak.state" });
  }

  private release(send: boolean): void {
    const previous = this.desiredRole ?? this.routedRole;
    this.muteImmediately();
    this.desiredRole = null;
    if (!send) {
      this.clearRouteAckDeadline();
      return;
    }
    if (previous === null || this.failed) return;
    const generation = this.legs[previous].generation;
    if (generation === null) return;
    const routeSequence = this.nextRouteSequence();
    if (routeSequence === null) return;
    this.routeSequence = routeSequence;
    this.acknowledgements.clear();
    this.sendJson(previous, presenterSpeakSet(
      this.options.callId,
      generation,
      this.routeSequence,
      false,
    ));
    this.startRouteAckDeadline();
  }

  private publishFrame(frame: ArrayBuffer): void {
    const role = this.routedRole;
    if (role === null || role !== this.desiredRole || !this.canSpeak()) return;
    const bytes = new Uint8Array(frame);
    if (bytes.byteLength !== PCM_FRAME_BYTES || bytes[0] !== PCM_HEADER) {
      this.protocolFailure("The browser produced an incompatible audio frame.");
      return;
    }
    const socket = this.legs[role].socket;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    if (socket.bufferedAmount >= SOCKET_BACKPRESSURE_BYTES) {
      this.replace("backpressure", "Presenter audio fell behind. Reconnect both legs to continue.");
      return;
    }
    socket.send(frame);
  }

  private sendJson(role: MediaRole, value: object): void {
    const socket = this.legs[role].socket;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(value));
  }

  private muteImmediately(): void {
    this.routedRole = null;
    this.options.resources.setMuted(true);
  }

  private replace(
    reason: "backpressure" | "device" | "socket",
    message: string,
  ): void {
    if (this.failed) return;
    this.failed = true;
    this.muteImmediately();
    this.options.resources.setFrameListener(null);
    this.removeResourceListener?.();
    this.removeResourceListener = null;
    this.clearTimers();
    for (const role of ROLES) {
      this.options.onEvent({ role, state: "reconnecting", type: "leg.state" });
      this.closeLeg(role, 1000);
    }
    this.options.onEvent({ reason, retryable: true, type: "replace" });
    this.options.onEvent({ message, retryable: true, type: "error" });
  }

  private protocolFailure(message: string): void {
    if (this.failed) return;
    this.failed = true;
    this.muteImmediately();
    this.options.resources.setFrameListener(null);
    this.removeResourceListener?.();
    this.removeResourceListener = null;
    this.clearTimers();
    for (const role of ROLES) {
      this.options.onEvent({ role, state: "failed", type: "leg.state" });
      this.closeLeg(role, 1000);
    }
    this.options.onEvent({ message, retryable: false, type: "error" });
    void this.closeResourcesOnce();
  }

  private closeLeg(role: MediaRole, code: number): void {
    const leg = this.legs[role];
    const socket = leg.socket;
    if (socket) {
      socket.onopen = null;
      socket.onmessage = null;
      socket.onerror = null;
      socket.onclose = null;
      if (socket.readyState < WebSocket.CLOSING) socket.close(code);
    }
    leg.socket = null;
    leg.generation = null;
    leg.waitingForPong = false;
    leg.missedPongs = 0;
  }

  private anySocket(): boolean {
    return ROLES.some((role) => this.legs[role].socket !== null);
  }

  private nextRouteSequence(): number | null {
    const current = Math.max(this.routeSequence, this.maxObservedRouteSequence);
    if (current >= Number.MAX_SAFE_INTEGER) {
      this.protocolFailure("The presenter audio route sequence was exhausted.");
      return null;
    }
    return current + 1;
  }

  private startTimers(): void {
    if (this.livenessTimer === null) {
      this.livenessTimer = setInterval(() => {
        for (const role of ROLES) {
          const leg = this.legs[role];
          if (leg.generation === null) continue;
          if (leg.waitingForPong) {
            leg.missedPongs += 1;
            if (leg.missedPongs >= 2) {
              this.replace("socket", "Presenter audio stopped responding. Reconnect both legs.");
              return;
            }
          }
          this.sendJson(role, mediaPing(this.options.callId, leg.generation));
          leg.waitingForPong = true;
        }
      }, LIVENESS_INTERVAL_MS);
    }
    if (this.replacementTimer === null) {
      this.replacementTimer = setTimeout(() => {
        this.replace("socket", "Presenter audio is ready to refresh. Reconnect both legs.");
      }, SOCKET_REPLACEMENT_MS);
    }
  }

  private clearTimers(): void {
    if (this.livenessTimer !== null) clearInterval(this.livenessTimer);
    if (this.replacementTimer !== null) clearTimeout(this.replacementTimer);
    this.livenessTimer = null;
    this.replacementTimer = null;
    if (this.handshakeTimer !== null) clearTimeout(this.handshakeTimer);
    this.handshakeTimer = null;
    this.clearRouteAckDeadline();
  }

  private startRouteAckDeadline(): void {
    this.clearRouteAckDeadline();
    this.routeAckTimer = setTimeout(() => {
      this.replace("socket", "Presenter audio routing was not acknowledged. Reconnect both legs.");
    }, ROUTE_ACK_DEADLINE_MS);
  }

  private clearRouteAckDeadline(): void {
    if (this.routeAckTimer !== null) clearTimeout(this.routeAckTimer);
    this.routeAckTimer = null;
  }

  private async closeResourcesOnce(): Promise<void> {
    if (this.resourcesClosed) return;
    this.resourcesClosed = true;
    await this.options.resources.close();
  }
}

function socketClose(code: number): { message: string; retryable: boolean } {
  switch (code) {
    case 4401:
      return { message: "The presenter session expired. Restore the protected presenter.", retryable: false };
    case 4403:
      return { message: "This browser is not authorized for presenter audio.", retryable: false };
    case 4404:
      return { message: "This conversation is no longer open, so its microphone closed.", retryable: false };
    case 4409:
      return { message: "This tab no longer controls the presenter session.", retryable: false };
    case 4413:
      return { message: "Presenter audio must be refreshed before it can continue.", retryable: false };
    case 4429:
      return { message: "Presenter audio is temporarily limited. Reconnect both legs.", retryable: true };
    default:
      return { message: "One presenter audio leg was interrupted. Reconnect both legs to continue.", retryable: true };
  }
}
