import { MEDIA_PROTOCOL_VERSION } from "./pcm";
import { decodeServerControl, type MediaRole } from "./protocol";

interface PresenterSpeakState {
  activeRole: MediaRole | null;
  callId: string;
  generation: number;
  routeSequence: number;
  schemaVersion: typeof MEDIA_PROTOCOL_VERSION;
  type: "presenter.speak.state";
}

type PresenterServerControl =
  | ReturnType<typeof decodeServerControl>
  | PresenterSpeakState;

type JsonRecord = Record<string, unknown>;

function record(value: unknown): JsonRecord {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error("Invalid presenter media control.");
  }
  return value as JsonRecord;
}

function exactKeys(value: JsonRecord, expected: readonly string[]): void {
  const actual = Object.keys(value).sort();
  const keys = [...expected].sort();
  if (actual.length !== keys.length || actual.some((key, index) => key !== keys[index])) {
    throw new Error("Invalid presenter media control shape.");
  }
}

export function decodePresenterServerControl(encoded: string): PresenterServerControl {
  let parsed: unknown;
  try {
    parsed = JSON.parse(encoded);
  } catch {
    throw new Error("Invalid presenter media control JSON.");
  }
  const value = record(parsed);
  if (value.type !== "presenter.speak.state") return decodeServerControl(encoded);
  exactKeys(value, [
    "type",
    "schemaVersion",
    "callId",
    "generation",
    "routeSequence",
    "activeRole",
  ]);
  if (
    value.schemaVersion !== MEDIA_PROTOCOL_VERSION
    || typeof value.callId !== "string"
    || value.callId.length === 0
    || !Number.isSafeInteger(value.generation)
    || (value.generation as number) < 1
    || !Number.isSafeInteger(value.routeSequence)
    || (value.routeSequence as number) < 1
    || (value.activeRole !== null && value.activeRole !== "caller" && value.activeRole !== "agent")
  ) {
    throw new Error("Invalid presenter media control state.");
  }
  return {
    activeRole: value.activeRole,
    callId: value.callId,
    generation: value.generation as number,
    routeSequence: value.routeSequence as number,
    schemaVersion: MEDIA_PROTOCOL_VERSION,
    type: "presenter.speak.state",
  };
}

export function presenterSpeakSet(
  callId: string,
  generation: number,
  routeSequence: number,
  active: boolean,
) {
  if (
    !Number.isSafeInteger(generation)
    || generation < 1
    || !Number.isSafeInteger(routeSequence)
    || routeSequence < 1
  ) {
    throw new Error("Presenter media sequence is outside the safe integer range.");
  }
  return {
    active,
    callId,
    generation,
    routeSequence,
    schemaVersion: MEDIA_PROTOCOL_VERSION,
    type: "presenter.speak.set" as const,
  };
}

export function createPresenterMediaSocketUrl(
  callId: string,
  role: MediaRole,
  pageUrl: URL | Location = window.location,
): string {
  const page = pageUrl instanceof URL ? pageUrl : new URL(pageUrl.href);
  const loopback = page.hostname === "localhost" || page.hostname === "127.0.0.1";
  if (page.protocol !== "https:" && !(page.protocol === "http:" && loopback)) {
    throw new Error("Voice media requires a secure same-origin page.");
  }
  const result = new URL(
    `/api/demo/presenter/calls/${encodeURIComponent(callId)}/media/${role}`,
    page.origin,
  );
  result.protocol = page.protocol === "https:" ? "wss:" : "ws:";
  return result.toString();
}
