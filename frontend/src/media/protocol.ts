import { MEDIA_PROTOCOL_VERSION } from "./pcm";

export type MediaRole = "caller" | "agent";
export type MediaConnection =
  | "not_required"
  | "awaiting"
  | "connecting"
  | "live"
  | "reconnecting"
  | "failed"
  | "closed";

interface VersionedControl {
  schemaVersion: typeof MEDIA_PROTOCOL_VERSION;
  type: string;
}

interface GenerationControl extends VersionedControl {
  callId: string;
  generation: number;
}

interface MediaReady extends GenerationControl {
  frameDurationMs: 20;
  muted: boolean;
  peerConnection: MediaConnection;
  role: MediaRole;
  sampleRateHertz: 16_000;
  type: "ready";
}

interface MediaCallActive extends GenerationControl {
  type: "call.active";
}

interface MediaPeerState extends GenerationControl {
  connection: MediaConnection;
  muted: boolean;
  role: MediaRole;
  type: "peer.state";
}

export interface MediaTranscript extends GenerationControl {
  role: MediaRole;
  text: string;
  transcriptId: string;
  type: "transcript.interim" | "transcript.provisional-final";
}

interface MediaDegraded extends GenerationControl {
  reason: string;
  type: "media.degraded";
}

interface MediaError extends GenerationControl {
  code: string;
  message: string;
  retryable: boolean;
  type: "error";
}

interface MediaPong extends GenerationControl {
  type: "pong";
}

interface MediaCallTerminal extends VersionedControl {
  callId: string;
  state: "complete" | "expired" | "failed";
  type: "call.terminal";
}

type ServerMediaControl =
  | MediaReady
  | MediaCallActive
  | MediaPeerState
  | MediaTranscript
  | MediaDegraded
  | MediaError
  | MediaPong
  | MediaCallTerminal;

interface MediaHelloInput {
  clientVersion: string;
  controllerEpoch: number;
  controllerId: string;
  lastSequence: number;
  mediaSessionId: string;
  traceparent?: string;
}

export function mediaHello(input: MediaHelloInput) {
  return {
    clientVersion: input.clientVersion,
    controllerEpoch: input.controllerEpoch,
    controllerId: input.controllerId,
    lastSequence: input.lastSequence,
    mediaSessionId: input.mediaSessionId,
    schemaVersion: MEDIA_PROTOCOL_VERSION,
    ...(input.traceparent ? { traceparent: input.traceparent } : {}),
    type: "hello" as const,
  };
}

export function mediaMute(callId: string, generation: number, muted: boolean) {
  return {
    callId,
    generation,
    muted,
    schemaVersion: MEDIA_PROTOCOL_VERSION,
    type: "mute.set" as const,
  };
}

export function mediaPing(callId: string, generation: number) {
  return {
    callId,
    generation,
    schemaVersion: MEDIA_PROTOCOL_VERSION,
    type: "ping" as const,
  };
}

export function createMediaSessionId(): string {
  const values = new Uint8Array(16);
  crypto.getRandomValues(values);
  return Array.from(values, (value) => value.toString(16).padStart(2, "0")).join("");
}

export function createMediaSocketUrl(
  callId: string,
  pageUrl: URL | Location = window.location,
): string {
  const page = pageUrl instanceof URL ? pageUrl : new URL(pageUrl.href);
  const loopback = page.hostname === "localhost" || page.hostname === "127.0.0.1";
  if (page.protocol !== "https:" && !(page.protocol === "http:" && loopback)) {
    throw new Error("Voice media requires a secure same-origin page.");
  }
  const result = new URL(
    `/api/v1/calls/${encodeURIComponent(callId)}/media`,
    page.origin,
  );
  result.protocol = page.protocol === "https:" ? "wss:" : "ws:";
  return result.toString();
}

type JsonRecord = Record<string, unknown>;

function assertRecord(value: unknown): asserts value is JsonRecord {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error("Invalid media control.");
  }
}

function exactKeys(value: JsonRecord, keys: readonly string[]): void {
  const actual = Object.keys(value).sort();
  const expected = [...keys].sort();
  if (actual.length !== expected.length || actual.some((key, index) => key !== expected[index])) {
    throw new Error("Invalid media control shape.");
  }
}

function stringField(value: JsonRecord, key: string): string {
  const field = value[key];
  if (typeof field !== "string" || field.length === 0) {
    throw new Error("Invalid media control field.");
  }
  return field;
}

function generationFields(value: JsonRecord): { callId: string; generation: number } {
  const generation = value.generation;
  if (!Number.isInteger(generation) || (generation as number) < 1) {
    throw new Error("Invalid media control generation.");
  }
  return { callId: stringField(value, "callId"), generation: generation as number };
}

function common(value: JsonRecord): void {
  if (value.schemaVersion !== MEDIA_PROTOCOL_VERSION || typeof value.type !== "string") {
    throw new Error("Invalid media control version.");
  }
}

function mediaConnection(value: unknown): MediaConnection {
  if (
    value !== "not_required" &&
    value !== "awaiting" &&
    value !== "connecting" &&
    value !== "live" &&
    value !== "reconnecting" &&
    value !== "failed" &&
    value !== "closed"
  ) {
    throw new Error("Invalid media control connection.");
  }
  return value;
}

function mediaRole(value: unknown): MediaRole {
  if (value !== "caller" && value !== "agent") {
    throw new Error("Invalid media control role.");
  }
  return value;
}

export function decodeServerControl(encoded: string): ServerMediaControl {
  let value: unknown;
  try {
    value = JSON.parse(encoded);
  } catch {
    throw new Error("Invalid media control JSON.");
  }
  assertRecord(value);
  common(value);
  const type = value.type;

  if (type === "ready") {
    exactKeys(value, [
      "type", "schemaVersion", "callId", "role", "generation",
      "sampleRateHertz", "frameDurationMs", "peerConnection", "muted",
    ]);
    const fields = generationFields(value);
    if (value.sampleRateHertz !== 16_000 || value.frameDurationMs !== 20 || typeof value.muted !== "boolean") {
      throw new Error("Invalid media control ready payload.");
    }
    return {
      ...fields,
      frameDurationMs: 20,
      muted: value.muted,
      peerConnection: mediaConnection(value.peerConnection),
      role: mediaRole(value.role),
      sampleRateHertz: 16_000,
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      type,
    };
  }
  if (type === "call.active" || type === "pong") {
    exactKeys(value, ["type", "schemaVersion", "callId", "generation"]);
    return {
      ...generationFields(value),
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      type,
    };
  }
  if (type === "peer.state") {
    exactKeys(value, [
      "type", "schemaVersion", "callId", "generation", "role", "connection", "muted",
    ]);
    if (typeof value.muted !== "boolean") throw new Error("Invalid media control mute state.");
    return {
      ...generationFields(value),
      connection: mediaConnection(value.connection),
      muted: value.muted,
      role: mediaRole(value.role),
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      type,
    };
  }
  if (type === "transcript.interim" || type === "transcript.provisional-final") {
    exactKeys(value, [
      "type", "schemaVersion", "callId", "generation", "role", "text", "transcriptId",
    ]);
    return {
      ...generationFields(value),
      role: mediaRole(value.role),
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      text: stringField(value, "text").slice(0, 4_000),
      transcriptId: stringField(value, "transcriptId"),
      type,
    };
  }
  if (type === "media.degraded") {
    exactKeys(value, [
      "type", "schemaVersion", "callId", "generation", "reason",
    ]);
    return {
      ...generationFields(value),
      reason: stringField(value, "reason"),
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      type,
    };
  }
  if (type === "error") {
    exactKeys(value, [
      "type", "schemaVersion", "callId", "generation", "code", "message", "retryable",
    ]);
    if (typeof value.retryable !== "boolean") throw new Error("Invalid media control error.");
    return {
      ...generationFields(value),
      code: stringField(value, "code"),
      message: stringField(value, "message"),
      retryable: value.retryable,
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      type,
    };
  }
  if (type === "call.terminal") {
    exactKeys(value, ["type", "schemaVersion", "callId", "state"]);
    const state = value.state;
    if (state !== "complete" && state !== "expired" && state !== "failed") {
      throw new Error("Invalid media control terminal state.");
    }
    return {
      callId: stringField(value, "callId"),
      schemaVersion: MEDIA_PROTOCOL_VERSION,
      state,
      type,
    };
  }
  throw new Error("Invalid media control type.");
}
