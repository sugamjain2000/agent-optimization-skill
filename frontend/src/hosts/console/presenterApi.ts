import type { CompanionEnvelopeV1 } from "@gecx/companion-kit";

import type { components } from "../../api/schema";

const BASE = "/api/demo/presenter";
const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/;
const SAFE_ERROR = /^[A-Z0-9_]{1,80}$/;
const SAFE_CORRELATION_ID = /^[0-9a-f]{32,64}$/;
const CALL_STATES = new Set<PresenterCallResponse["state"]>([
  "offering",
  "connecting",
  "active",
  "reconnecting",
  "declined",
  "expired",
  "failed",
  "complete",
]);
const AUDIO_TRANSPORTS = new Set<PresenterCallResponse["audioTransport"]>([
  "browser_microphone",
  "paired_browser",
  "twilio_phone",
]);

export type PresenterSessionResponse = components["schemas"]["PresenterSessionResponse"];
export type PresenterControllerResponse = components["schemas"]["PresenterControllerResponse"];
export type PresenterCallResponse = components["schemas"]["PresenterCallResponse"];
export type PresenterMessageRequest = components["schemas"]["PresenterMessageRequest"];
export type CallAudioTransport = PresenterCallResponse["audioTransport"];
/** The transports a presenter call may start with; the paired browser
 * transport belongs to the paired host, never a presenter start request. */
export type PresenterAudioTransport = Exclude<CallAudioTransport, "paired_browser">;

export interface PresenterAuthority {
  controllerId: string;
  epoch: number;
}

export interface PresenterReplayResponse {
  conversationId: string;
  events: CompanionEnvelopeV1[];
  latestSequence: number;
  nextSequence: number;
  replayComplete: boolean;
}

export class PresenterApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly correlationId?: string,
  ) {
    super(message);
    this.name = "PresenterApiError";
  }
}

export interface PresenterAccessClient {
  readonly controllerId: string;
  primeBrowser(): Promise<void>;
  recoverSession(): Promise<PresenterSessionResponse>;
  createSession(): Promise<PresenterSessionResponse>;
  getCurrentSession(authority: PresenterAuthority): Promise<PresenterSessionResponse>;
  claimController(takeOver: boolean): Promise<PresenterControllerResponse>;
  getCurrentCall(authority: PresenterAuthority): Promise<PresenterCallResponse | null>;
  startCall(
    modality: "chat" | "voice",
    authority: PresenterAuthority,
    idempotencyKey: string,
    audioTransport?: PresenterAudioTransport,
  ): Promise<PresenterCallResponse>;
  getCall(callId: string, authority: PresenterAuthority): Promise<PresenterCallResponse>;
  endCall(
    callId: string,
    authority: PresenterAuthority,
    idempotencyKey: string,
  ): Promise<PresenterCallResponse>;
  resetCall(
    callId: string,
    authority: PresenterAuthority,
    idempotencyKey: string,
  ): Promise<PresenterCallResponse>;
  getEvents(
    callId: string,
    authority: PresenterAuthority,
    afterSequence: number,
    limit?: number,
  ): Promise<PresenterReplayResponse>;
  sendMessage(
    callId: string,
    authority: PresenterAuthority,
    request: PresenterMessageRequest,
  ): Promise<CompanionEnvelopeV1>;
}

type JsonObject = Record<string, unknown>;
type Parser<T> = (value: unknown) => T;

function object(value: unknown): JsonObject {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw invalidResponse();
  }
  return value as JsonObject;
}

function string(value: unknown): string {
  if (typeof value !== "string" || value.length === 0) throw invalidResponse();
  return value;
}

function safeId(value: unknown): string {
  const result = string(value);
  if (!SAFE_ID.test(result)) throw invalidResponse();
  return result;
}

function integer(value: unknown, minimum = 1): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < minimum) {
    throw invalidResponse();
  }
  return value;
}

function timestamp(value: unknown): string {
  const result = string(value);
  if (Number.isNaN(Date.parse(result))) throw invalidResponse();
  return result;
}

function nullableTimestamp(value: unknown): string | null {
  return value === null || value === undefined ? null : timestamp(value);
}

function nullableString(value: unknown): string | null {
  return value === null || value === undefined ? null : string(value);
}

function boolean(value: unknown): boolean {
  if (typeof value !== "boolean") throw invalidResponse();
  return value;
}

function invalidResponse(): PresenterApiError {
  return new PresenterApiError(
    502,
    "INVALID_RESPONSE",
    "The protected presenter response could not be verified.",
  );
}

function parseSession(value: unknown): PresenterSessionResponse {
  const data = object(value);
  if (data.state !== "active") throw invalidResponse();
  return {
    tenantSlug: string(data.tenantSlug),
    roomSlug: string(data.roomSlug),
    roomGeneration: integer(data.roomGeneration),
    runtimeRevision: integer(data.runtimeRevision),
    state: "active",
    sessionExpiresAt: timestamp(data.sessionExpiresAt),
    controllerEpoch: integer(data.controllerEpoch),
    controllerLeaseExpiresAt: timestamp(data.controllerLeaseExpiresAt),
  };
}

function parseController(value: unknown): PresenterControllerResponse {
  const data = object(value);
  return {
    epoch: integer(data.epoch),
    leaseExpiresAt: timestamp(data.leaseExpiresAt),
  };
}

function parseCall(value: unknown): PresenterCallResponse {
  const data = object(value);
  const modality = data.modality;
  const state = data.state;
  const audioTransport = data.audioTransport;
  if (
    (modality !== "chat" && modality !== "voice")
    || !CALL_STATES.has(state as PresenterCallResponse["state"])
    || !AUDIO_TRANSPORTS.has(audioTransport as PresenterCallResponse["audioTransport"])
  ) {
    throw invalidResponse();
  }
  return {
    callId: safeId(data.callId),
    modality,
    audioTransport: audioTransport as PresenterCallResponse["audioTransport"],
    state: state as PresenterCallResponse["state"],
    createdAt: timestamp(data.createdAt),
    updatedAt: timestamp(data.updatedAt),
    acceptedAt: timestamp(data.acceptedAt),
    activeAt: nullableTimestamp(data.activeAt),
    endedAt: nullableTimestamp(data.endedAt),
    failureCode: nullableString(data.failureCode),
  };
}

function parseEvent(value: unknown): CompanionEnvelopeV1 {
  const data = object(value);
  const payload = object(data.payload);
  if (data.schemaVersion !== "companion_event_v1") throw invalidResponse();
  const sequence = integer(data.sequence);
  const event = {
    schemaVersion: "companion_event_v1",
    eventId: safeId(data.eventId),
    conversationId: safeId(data.conversationId),
    sequence,
    occurredAt: timestamp(data.occurredAt),
    kind: string(data.kind),
    payload,
  };
  if (event.kind.length > 80 || string(payload.type).length > 80) throw invalidResponse();
  return event as CompanionEnvelopeV1;
}

function parseReplay(value: unknown, expectedCallId: string): PresenterReplayResponse {
  const data = object(value);
  const conversationId = safeId(data.conversationId);
  if (conversationId !== expectedCallId || !Array.isArray(data.events)) throw invalidResponse();
  const events = data.events.map(parseEvent);
  if (events.some((event) => event.conversationId !== conversationId)) throw invalidResponse();
  return {
    conversationId,
    events,
    latestSequence: integer(data.latestSequence, 0),
    nextSequence: integer(data.nextSequence, 0),
    replayComplete: boolean(data.replayComplete),
  };
}

function randomHex(byteLength: number): string {
  const bytes = new Uint8Array(byteLength);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}

function randomId(prefix: string): string {
  return `${prefix}_${randomHex(16)}`;
}

function traceHeaders(): Headers {
  const traceId = randomHex(16);
  const spanId = randomHex(8);
  return new Headers({
    traceparent: `00-${traceId}-${spanId}-01`,
    "X-Correlation-ID": traceId,
  });
}

function authorityHeaders(authority: PresenterAuthority): Headers {
  const headers = traceHeaders();
  headers.set("X-Presenter-Controller-ID", authority.controllerId);
  headers.set("X-Presenter-Controller-Epoch", String(authority.epoch));
  return headers;
}

function jsonHeaders(headers = traceHeaders()): Headers {
  headers.set("Content-Type", "application/json");
  return headers;
}

async function serverError(response: Response): Promise<PresenterApiError> {
  try {
    const body = object(await response.json());
    const detail = object(body.error);
    const code = string(detail.code);
    const correlationId = string(detail.correlationId);
    const message = string(detail.message);
    if (!SAFE_ERROR.test(code) || !SAFE_CORRELATION_ID.test(correlationId) || message.length > 240) {
      throw invalidResponse();
    }
    return new PresenterApiError(response.status, code, message, correlationId);
  } catch (error) {
    if (error instanceof PresenterApiError && error.code !== "INVALID_RESPONSE") return error;
    return new PresenterApiError(
      response.status,
      `HTTP_${response.status}`,
      "The protected presenter request could not be completed.",
    );
  }
}

interface RequestOptions {
  origin: string;
  fetcher: typeof fetch;
}

function requestUrl(origin: string, path: string): URL {
  const url = new URL(path, origin);
  if (url.origin !== new URL(origin).origin) {
    throw new Error("Presenter API requests must remain same-origin");
  }
  return url;
}

async function request<T>(
  options: RequestOptions,
  path: string,
  init: RequestInit,
  parser: Parser<T>,
): Promise<T> {
  let response: Response;
  try {
    response = await options.fetcher(requestUrl(options.origin, path), {
      ...init,
      credentials: "include",
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof PresenterApiError) throw error;
    throw new PresenterApiError(
      0,
      "NETWORK_UNAVAILABLE",
      "The protected presenter runtime is unavailable. Check the connection and try again.",
    );
  }
  if (!response.ok) throw await serverError(response);
  try {
    return parser(await response.json());
  } catch (error) {
    if (error instanceof PresenterApiError) throw error;
    throw invalidResponse();
  }
}

async function requestEmpty(
  options: RequestOptions,
  path: string,
  init: RequestInit,
): Promise<void> {
  let response: Response;
  try {
    response = await options.fetcher(requestUrl(options.origin, path), {
      ...init,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new PresenterApiError(
      0,
      "NETWORK_UNAVAILABLE",
      "The protected presenter runtime is unavailable. Check the connection and try again.",
    );
  }
  if (!response.ok) throw await serverError(response);
}

async function requestOptional<T>(
  options: RequestOptions,
  path: string,
  init: RequestInit,
  parser: Parser<T>,
): Promise<T | null> {
  let response: Response;
  try {
    response = await options.fetcher(requestUrl(options.origin, path), {
      ...init,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new PresenterApiError(
      0,
      "NETWORK_UNAVAILABLE",
      "The protected presenter runtime is unavailable. Check the connection and try again.",
    );
  }
  if (response.status === 204) return null;
  if (!response.ok) throw await serverError(response);
  try {
    return parser(await response.json());
  } catch (error) {
    if (error instanceof PresenterApiError) throw error;
    throw invalidResponse();
  }
}

interface PresenterClientOptions {
  controllerId?: string;
  origin?: string;
  fetch?: typeof fetch;
}

export function createPresenterAccessClient(
  clientOptions: PresenterClientOptions = {},
): PresenterAccessClient {
  const controllerId = clientOptions.controllerId ?? randomId("presenter-tab");
  if (!SAFE_ID.test(controllerId)) {
    throw new Error("controllerId must be one safe 8-128 character identifier");
  }
  const origin = clientOptions.origin
    ?? (typeof window === "object" ? window.location.origin : "http://127.0.0.1");
  const options: RequestOptions = {
    origin,
    fetcher: clientOptions.fetch ?? globalThis.fetch.bind(globalThis),
  };

  return {
    controllerId,
    primeBrowser: () => requestEmpty(options, `${BASE}/browser`, {
      method: "GET",
      headers: traceHeaders(),
    }),
    recoverSession: () => request(options, `${BASE}/session/recover`, {
      method: "POST",
      headers: traceHeaders(),
    }, parseSession),
    createSession: () => {
      const headers = traceHeaders();
      headers.set("X-Presenter-Controller-ID", controllerId);
      return request(options, `${BASE}/session`, { method: "POST", headers }, parseSession);
    },
    getCurrentSession: (authority) => request(options, `${BASE}/session`, {
      method: "GET",
      headers: authorityHeaders(authority),
    }, parseSession),
    claimController: (takeOver) => {
      const headers = jsonHeaders();
      headers.set("X-Presenter-Controller-ID", controllerId);
      return request(options, `${BASE}/session/controller`, {
        method: "PUT",
        headers,
        body: JSON.stringify({ takeOver }),
      }, parseController);
    },
    getCurrentCall: (authority) => requestOptional(options, `${BASE}/calls/current`, {
      method: "GET",
      headers: authorityHeaders(authority),
    }, parseCall),
    startCall: (modality, authority, idempotencyKey, audioTransport) => request(
      options,
      `${BASE}/calls`,
      {
        method: "POST",
        headers: jsonHeaders(authorityHeaders(authority)),
        body: JSON.stringify(
          audioTransport === undefined
            ? { modality, idempotencyKey }
            : { modality, audioTransport, idempotencyKey },
        ),
      },
      parseCall,
    ),
    getCall: (callId, authority) => request(
      options,
      `${BASE}/calls/${encodeURIComponent(callId)}`,
      { method: "GET", headers: authorityHeaders(authority) },
      parseCall,
    ),
    endCall: (callId, authority, idempotencyKey) => request(
      options,
      `${BASE}/calls/${encodeURIComponent(callId)}/end`,
      {
        method: "POST",
        headers: jsonHeaders(authorityHeaders(authority)),
        body: JSON.stringify({ idempotencyKey }),
      },
      parseCall,
    ),
    resetCall: (callId, authority, idempotencyKey) => request(
      options,
      `${BASE}/calls/${encodeURIComponent(callId)}/reset`,
      {
        method: "POST",
        headers: jsonHeaders(authorityHeaders(authority)),
        body: JSON.stringify({ idempotencyKey }),
      },
      parseCall,
    ),
    getEvents: (callId, authority, afterSequence, limit = 200) => {
      const query = new URLSearchParams({
        afterSequence: String(afterSequence),
        limit: String(limit),
      });
      return request(
        options,
        `${BASE}/calls/${encodeURIComponent(callId)}/events?${query}`,
        { method: "GET", headers: authorityHeaders(authority) },
        (value) => parseReplay(value, callId),
      );
    },
    sendMessage: (callId, authority, message) => request(
      options,
      `${BASE}/calls/${encodeURIComponent(callId)}/messages`,
      {
        method: "POST",
        headers: jsonHeaders(authorityHeaders(authority)),
        body: JSON.stringify(message),
      },
      parseEvent,
    ),
  };
}

export function createPresenterActionId(
  prefix: "start" | "end" | "reset" | "message" | "inquiry" | "summary",
): string {
  return randomId(prefix);
}

export function getStablePresenterControllerId(
  storage: Pick<Storage, "getItem" | "setItem"> | null = typeof sessionStorage === "object" ? sessionStorage : null,
): string {
  const key = "gecx.presenter.controller.v1";
  const existing = storage?.getItem(key);
  if (existing && SAFE_ID.test(existing)) return existing;
  const created = randomId("presenter-tab");
  storage?.setItem(key, created);
  return created;
}
