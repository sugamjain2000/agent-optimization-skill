import type { CompanionEnvelopeV1 } from "@gecx/companion-kit";

// Exact browser projections of the paired Pydantic responses. The default
// OpenAPI export omits deployment-disabled paired routes, so this boundary
// validates unknown JSON at runtime instead of asserting generated types.
export type RoomRole = "caller" | "agent";
type Occupancy = "open" | "claimed";
type TabState = "none" | "active" | "disconnected";
export type PresenceState = "offline" | "available" | "reserved" | "active";
export type CallState = "offering" | "connecting" | "active" | "reconnecting" | "declined" | "expired" | "failed" | "complete";

export interface PublicRoleStatus {
  occupancy: Occupancy;
  tabState: TabState;
  releaseAt: string | null;
}

export interface PublicAccessResponse {
  tenantSlug: string;
  roomSlug: string;
  runtimeRevision: number;
  callerStatus: PublicRoleStatus;
  agentStatus: PublicRoleStatus;
}

export interface SessionResponse {
  tenantSlug: string;
  role: RoomRole;
  instance: {
    slug: string;
    generation: number;
    callerClaimed: boolean;
    agentClaimed: boolean;
  };
  state: "active";
  runtimeRevision: number;
  activeCallId: string | null;
  controller: {
    controlledByThisTab: boolean;
    epoch: number;
    leaseExpiresAt: string;
  };
}

export interface ControllerAuthority {
  controllerId: string;
  epoch: number;
}

export interface ControllerResponse {
  epoch: number;
  leaseExpiresAt: string;
}

export interface PresenceResponse {
  state: PresenceState;
  availableSince: string | null;
  leaseExpiresAt: string;
}

export interface CallResponse {
  callId: string;
  modality: "chat" | "voice";
  state: CallState;
  offerExpiresAt: string;
  createdAt: string;
  updatedAt: string;
  acceptedAt: string | null;
  activeAt: string | null;
  endedAt: string | null;
  failureCode: string | null;
}

export class RoomApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly correlationId?: string,
  ) {
    super(message);
    this.name = "RoomApiError";
  }
}

export interface RoomAccessClient {
  readonly controllerId: string;
  getPublicAccess(): Promise<PublicAccessResponse>;
  getCurrentSession(): Promise<SessionResponse>;
  recoverSession(): Promise<SessionResponse>;
  join(role: RoomRole, access: PublicAccessResponse, idempotencyKey: string): Promise<SessionResponse>;
  claimController(takeOver: boolean): Promise<ControllerResponse>;
  releaseController(authority: ControllerAuthority): Promise<ControllerResponse>;
  leaveSession(authority: ControllerAuthority): Promise<void>;
  setPresence(state: "offline" | "available", authority: ControllerAuthority, idempotencyKey: string): Promise<PresenceResponse>;
  heartbeatPresence(authority: ControllerAuthority): Promise<PresenceResponse>;
  getCurrentOffer(authority: ControllerAuthority): Promise<CallResponse | null>;
  startCall(modality: "chat" | "voice", authority: ControllerAuthority, idempotencyKey: string): Promise<CallResponse>;
  acceptCall(callId: string, authority: ControllerAuthority, idempotencyKey: string): Promise<CallResponse>;
  declineCall(callId: string, authority: ControllerAuthority, idempotencyKey: string): Promise<CallResponse>;
  endCall(callId: string, authority: ControllerAuthority, idempotencyKey: string): Promise<CallResponse>;
  resetCall(callId: string, authority: ControllerAuthority, idempotencyKey: string): Promise<CallResponse>;
  getCall(callId: string, authority: ControllerAuthority): Promise<CallResponse>;
  getEvents(callId: string, authority: ControllerAuthority, afterSequence: number, limit?: number): Promise<EventReplayResponse>;
  sendMessage(callId: string, authority: ControllerAuthority, request: SendMessageRequest): Promise<CompanionEnvelopeV1>;
}

export interface SendMessageRequest {
  messageId: string;
  text: string;
  idempotencyKey: string;
  lastSequence: number;
}

export interface EventReplayResponse {
  conversationId: string;
  events: CompanionEnvelopeV1[];
  latestSequence: number;
  nextSequence: number;
  replayComplete: boolean;
}

interface ClientOptions {
  controllerId?: string;
  tenantSlug?: string;
  /**
   * When set, the controller id is kept in this tab's sessionStorage under
   * this key, so a reload (or a dev-server full reload) is still the same
   * tab to the server instead of "another tab" that has to take the seat
   * over (UIM-67). sessionStorage is per tab; a duplicated tab inherits the
   * id, and the server's epoch fencing settles that the way it always did.
   */
  controllerStorageKey?: string;
}

/** The key both live hosts use, so one tab is one controller across reloads. */
export const TAB_CONTROLLER_STORAGE_KEY = "aa-console.paired.controller";

function persistedControllerId(storageKey: string | undefined): string {
  if (storageKey === undefined) return randomId("tab");
  try {
    const stored = window.sessionStorage.getItem(storageKey);
    if (stored !== null && SAFE_ID.test(stored)) return stored;
    const minted = randomId("tab");
    window.sessionStorage.setItem(storageKey, minted);
    return minted;
  } catch {
    return randomId("tab");
  }
}

type JsonObject = Record<string, unknown>;
type Parser<T> = (value: unknown) => T;

const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/;
const SAFE_ERROR = /^[A-Z0-9_]{1,80}$/;
const ROLE = new Set<RoomRole>(["caller", "agent"]);
const OCCUPANCY = new Set<Occupancy>(["open", "claimed"]);
const TAB_STATE = new Set<TabState>(["none", "active", "disconnected"]);
const PRESENCE = new Set<PresenceState>(["offline", "available", "reserved", "active"]);
const CALL_STATE = new Set<CallState>(["offering", "connecting", "active", "reconnecting", "declined", "expired", "failed", "complete"]);

function object(value: unknown): JsonObject {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw invalidResponse();
  return value as JsonObject;
}

function string(value: unknown): string {
  if (typeof value !== "string" || value.length === 0) throw invalidResponse();
  return value;
}

function nullableString(value: unknown): string | null {
  return value === null ? null : string(value);
}

function integer(value: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1) throw invalidResponse();
  return value;
}

function nonnegativeInteger(value: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) throw invalidResponse();
  return value;
}

function boolean(value: unknown): boolean {
  if (typeof value !== "boolean") throw invalidResponse();
  return value;
}

function timestamp(value: unknown): string {
  const result = string(value);
  if (Number.isNaN(Date.parse(result))) throw invalidResponse();
  return result;
}

function nullableTimestamp(value: unknown): string | null {
  return value === null ? null : timestamp(value);
}

function enumValue<T extends string>(value: unknown, allowed: Set<T>): T {
  const result = string(value);
  if (!allowed.has(result as T)) throw invalidResponse();
  return result as T;
}

function invalidResponse(): RoomApiError {
  return new RoomApiError(502, "INVALID_RESPONSE", "Room status could not be verified.");
}

function parseRoleStatus(value: unknown): PublicRoleStatus {
  const data = object(value);
  return {
    occupancy: enumValue(data.occupancy, OCCUPANCY),
    tabState: enumValue(data.tabState, TAB_STATE),
    releaseAt: nullableTimestamp(data.releaseAt),
  };
}

function parsePublicAccess(value: unknown): PublicAccessResponse {
  const data = object(value);
  return {
    tenantSlug: string(data.tenantSlug),
    roomSlug: string(data.roomSlug),
    runtimeRevision: integer(data.runtimeRevision),
    callerStatus: parseRoleStatus(data.callerStatus),
    agentStatus: parseRoleStatus(data.agentStatus),
  };
}

function parseSession(value: unknown): SessionResponse {
  const data = object(value);
  const instance = object(data.instance);
  const controller = object(data.controller);
  if (data.state !== "active") throw invalidResponse();
  return {
    tenantSlug: string(data.tenantSlug),
    role: enumValue(data.role, ROLE),
    instance: {
      slug: string(instance.slug),
      generation: integer(instance.generation),
      callerClaimed: boolean(instance.callerClaimed),
      agentClaimed: boolean(instance.agentClaimed),
    },
    state: "active",
    runtimeRevision: integer(data.runtimeRevision),
    activeCallId: nullableString(data.activeCallId),
    controller: {
      controlledByThisTab: boolean(controller.controlledByThisTab),
      epoch: integer(controller.epoch),
      leaseExpiresAt: timestamp(controller.leaseExpiresAt),
    },
  };
}

function parseController(value: unknown): ControllerResponse {
  const data = object(value);
  return { epoch: integer(data.epoch), leaseExpiresAt: timestamp(data.leaseExpiresAt) };
}

function parsePresence(value: unknown): PresenceResponse {
  const data = object(value);
  return {
    state: enumValue(data.state, PRESENCE),
    availableSince: nullableTimestamp(data.availableSince),
    leaseExpiresAt: timestamp(data.leaseExpiresAt),
  };
}

function parseCall(value: unknown): CallResponse {
  const data = object(value);
  const modality = enumValue(data.modality, new Set(["chat", "voice"] as const));
  return {
    callId: string(data.callId),
    modality,
    state: enumValue(data.state, CALL_STATE),
    offerExpiresAt: timestamp(data.offerExpiresAt),
    createdAt: timestamp(data.createdAt),
    updatedAt: timestamp(data.updatedAt),
    acceptedAt: nullableTimestamp(data.acceptedAt),
    activeAt: nullableTimestamp(data.activeAt),
    endedAt: nullableTimestamp(data.endedAt),
    failureCode: nullableString(data.failureCode),
  };
}

function parseHumanMessageEvent(value: unknown): CompanionEnvelopeV1 {
  const data = object(value);
  const payload = object(data.payload);
  if (
    data.schemaVersion !== "companion_event_v1"
    || data.kind !== "message.upsert"
    || payload.type !== "human_message"
  ) throw invalidResponse();
  const authorRole = enumValue(payload.authorRole, new Set(["end_user", "human_agent"] as const));
  const sequence = data.sequence;
  if (typeof sequence !== "number" || !Number.isInteger(sequence) || sequence < 1) throw invalidResponse();
  return {
    schemaVersion: "companion_event_v1",
    eventId: string(data.eventId),
    conversationId: string(data.conversationId),
    sequence,
    occurredAt: timestamp(data.occurredAt),
    kind: "message.upsert",
    payload: {
      type: "human_message",
      messageId: string(payload.messageId),
      authorRole,
      text: string(payload.text),
    },
  };
}

function parseCompanionEvent(value: unknown): CompanionEnvelopeV1 {
  const data = object(value);
  const payload = object(data.payload);
  if (payload.type === "human_message") return parseHumanMessageEvent(value);
  if (data.schemaVersion !== "companion_event_v1") throw invalidResponse();
  const kind = string(data.kind);
  const eventId = string(data.eventId);
  const conversationId = string(data.conversationId);
  const payloadType = string(payload.type);
  if (kind.length > 80 || eventId.length > 128 || conversationId.length > 128 || payloadType.length > 80) {
    throw invalidResponse();
  }
  return {
    schemaVersion: "companion_event_v1",
    eventId,
    conversationId,
    sequence: integer(data.sequence),
    occurredAt: timestamp(data.occurredAt),
    kind,
    payload,
  } as CompanionEnvelopeV1;
}

function parseReplay(value: unknown, expectedConversationId: string): EventReplayResponse {
  const data = object(value);
  const conversationId = string(data.conversationId);
  if (conversationId !== expectedConversationId || !Array.isArray(data.events)) throw invalidResponse();
  const events = data.events.map(parseCompanionEvent);
  if (events.some(event => event.conversationId !== conversationId)) throw invalidResponse();
  return {
    conversationId,
    events,
    latestSequence: nonnegativeInteger(data.latestSequence),
    nextSequence: nonnegativeInteger(data.nextSequence),
    replayComplete: boolean(data.replayComplete),
  };
}

function randomId(prefix: string): string {
  return `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
}

function traceHeaders(): Headers {
  const traceId = crypto.randomUUID().replaceAll("-", "");
  const spanId = crypto.randomUUID().replaceAll("-", "").slice(0, 16);
  return new Headers({
    traceparent: `00-${traceId}-${spanId}-01`,
    "X-Correlation-ID": traceId,
  });
}

function authorityHeaders(authority: ControllerAuthority): Headers {
  const headers = traceHeaders();
  headers.set("X-Pilot-Controller-ID", authority.controllerId);
  headers.set("X-Pilot-Controller-Epoch", String(authority.epoch));
  return headers;
}

async function serverError(response: Response): Promise<RoomApiError> {
  try {
    const body = object(await response.json());
    const detail = object(body.error);
    const code = string(detail.code);
    const correlationId = string(detail.correlationId);
    const message = string(detail.message);
    if (!SAFE_ERROR.test(code) || !SAFE_ID.test(correlationId) || message.length > 240) throw invalidResponse();
    return new RoomApiError(response.status, code, message, correlationId);
  } catch (error) {
    if (error instanceof RoomApiError && error.code !== "INVALID_RESPONSE") return error;
    return new RoomApiError(response.status, `HTTP_${response.status}`, "The room request could not be completed.");
  }
}

async function request<T>(path: string, init: RequestInit, parser: Parser<T>): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { ...init, credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new RoomApiError(0, "NETWORK_UNAVAILABLE", "The signed room is unavailable. Check your connection and try again.");
  }
  if (!response.ok) throw await serverError(response);
  try {
    return parser(await response.json());
  } catch (error) {
    if (error instanceof RoomApiError) throw error;
    throw invalidResponse();
  }
}

async function requestEmpty(path: string, init: RequestInit): Promise<void> {
  let response: Response;
  try {
    response = await fetch(path, { ...init, credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new RoomApiError(0, "NETWORK_UNAVAILABLE", "The signed room is unavailable. Check your connection and try again.");
  }
  if (!response.ok) throw await serverError(response);
}

async function requestOptional<T>(path: string, init: RequestInit, parser: Parser<T>): Promise<T | null> {
  let response: Response;
  try {
    response = await fetch(path, { ...init, credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new RoomApiError(0, "NETWORK_UNAVAILABLE", "The signed room is unavailable. Check your connection and try again.");
  }
  if (response.status === 204) return null;
  if (!response.ok) throw await serverError(response);
  try {
    return parser(await response.json());
  } catch (error) {
    if (error instanceof RoomApiError) throw error;
    throw invalidResponse();
  }
}

function jsonHeaders(headers = traceHeaders()): Headers {
  headers.set("Content-Type", "application/json");
  return headers;
}

export function createRoomAccessClient(options: ClientOptions = {}): RoomAccessClient {
  const controllerId = options.controllerId ?? persistedControllerId(options.controllerStorageKey);
  const tenantSlug = options.tenantSlug ?? "demo-tenant";
  if (!SAFE_ID.test(controllerId)) throw new Error("controllerId must be one safe 8-128 character identifier");

  return {
    controllerId,
    getPublicAccess: () => request(`/api/v1/tenants/${encodeURIComponent(tenantSlug)}/public`, { method: "GET", headers: traceHeaders() }, parsePublicAccess),
    getCurrentSession: () => {
      const headers = traceHeaders();
      headers.set("X-Pilot-Controller-ID", controllerId);
      return request("/api/v1/session", { method: "GET", headers }, parseSession);
    },
    recoverSession: () => request("/api/v1/session/recover", { method: "POST", headers: traceHeaders() }, parseSession),
    join: (role, access, idempotencyKey) => {
      const headers = jsonHeaders();
      headers.set("Idempotency-Key", idempotencyKey);
      return request("/api/v1/sessions", {
        method: "POST",
        headers,
        body: JSON.stringify({ tenantSlug: access.tenantSlug, instanceSlug: access.roomSlug, role, controllerId }),
      }, parseSession);
    },
    claimController: takeOver => request("/api/v1/session/controller", {
      method: "PUT",
      headers: jsonHeaders(),
      body: JSON.stringify({ controllerId, takeOver }),
    }, parseController),
    releaseController: authority => request("/api/v1/session/controller", {
      method: "DELETE",
      headers: authorityHeaders(authority),
      keepalive: true,
    }, parseController),
    leaveSession: authority => requestEmpty("/api/v1/session", {
      method: "DELETE",
      headers: authorityHeaders(authority),
    }),
    setPresence: (state, authority, idempotencyKey) => request("/api/v1/agent/presence", {
      method: "PUT",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ state, idempotencyKey }),
    }, parsePresence),
    heartbeatPresence: authority => request("/api/v1/agent/heartbeat", {
      method: "POST",
      headers: authorityHeaders(authority),
    }, parsePresence),
    getCurrentOffer: authority => requestOptional("/api/v1/agent/offer", {
      method: "GET",
      headers: authorityHeaders(authority),
    }, parseCall),
    startCall: (modality, authority, idempotencyKey) => request("/api/v1/calls", {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ modality, idempotencyKey }),
    }, parseCall),
    acceptCall: (callId, authority, idempotencyKey) => request(`/api/v1/calls/${encodeURIComponent(callId)}/accept`, {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ idempotencyKey }),
    }, parseCall),
    declineCall: (callId, authority, idempotencyKey) => request(`/api/v1/calls/${encodeURIComponent(callId)}/decline`, {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ idempotencyKey }),
    }, parseCall),
    endCall: (callId, authority, idempotencyKey) => request(`/api/v1/calls/${encodeURIComponent(callId)}/end`, {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ idempotencyKey }),
    }, parseCall),
    resetCall: (callId, authority, idempotencyKey) => request(`/api/v1/calls/${encodeURIComponent(callId)}/reset`, {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify({ idempotencyKey }),
    }, parseCall),
    getCall: (callId, authority) => request(`/api/v1/calls/${encodeURIComponent(callId)}`, {
      method: "GET",
      headers: authorityHeaders(authority),
    }, parseCall),
    getEvents: (callId, authority, afterSequence, limit = 200) => {
      const query = new URLSearchParams({ afterSequence: String(afterSequence), limit: String(limit) });
      return request(`/api/v1/calls/${encodeURIComponent(callId)}/events?${query}`, {
        method: "GET",
        headers: authorityHeaders(authority),
      }, value => parseReplay(value, callId));
    },
    sendMessage: (callId, authority, message) => request(`/api/v1/calls/${encodeURIComponent(callId)}/messages`, {
      method: "POST",
      headers: jsonHeaders(authorityHeaders(authority)),
      body: JSON.stringify(message),
    }, parseHumanMessageEvent),
  };
}

export function createActionId(prefix: "join" | "presence" | "start" | "accept" | "decline" | "end" | "reset" | "message" | "inquiry" | "summary"): string {
  return randomId(prefix);
}
