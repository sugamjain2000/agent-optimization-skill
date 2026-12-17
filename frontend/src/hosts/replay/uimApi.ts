/** Replay UIM runtime API: connector token, tape status, and controls.
 *
 * These endpoints exist only where the replay service composes its UIM
 * runtime — a shell serving artifact bytes alone answers 404, which is how
 * the host knows the real transport is mounted. */

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonempty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

export interface ReplayUimSession {
  /** Connector token — the module's REST Authorization and socket auth. */
  token: string;
  conversationProfile: string;
  standbyConversation?: string;
  /** The synthetic replay conversation the module subscribes to. */
  conversation: string;
}

export interface ReplayUimBeat {
  step: number;
  title: string;
}

export interface ReplayUimStatus {
  conversation: string;
  step: number;
  total: number;
  playing: boolean;
  finished: boolean;
  beats: ReplayUimBeat[];
  /** Present on seek responses: the module must remount for a rewind. */
  remount?: boolean;
}

function parseSession(value: unknown): ReplayUimSession {
  if (!object(value) || !nonempty(value.token) || !nonempty(value.conversationProfile)
    || !nonempty(value.conversation)
    || (value.standbyConversation !== undefined && typeof value.standbyConversation !== "string")) {
    throw new Error("The Replay service returned an invalid UI-module session.");
  }
  return value as unknown as ReplayUimSession;
}

function parseStatus(value: unknown): ReplayUimStatus {
  const invalid = () => new Error("The Replay service returned an invalid UI-module status.");
  if (!object(value) || !nonempty(value.conversation)
    || typeof value.step !== "number" || typeof value.total !== "number"
    || typeof value.playing !== "boolean" || typeof value.finished !== "boolean"
    || !Array.isArray(value.beats)
    || !value.beats.every(beat => object(beat) && typeof beat.step === "number" && nonempty(beat.title))) {
    throw invalid();
  }
  if (value.remount !== undefined && typeof value.remount !== "boolean") throw invalid();
  return value as unknown as ReplayUimStatus;
}

async function readJson(response: Response, label: string): Promise<unknown> {
  try { return await response.json(); }
  catch { throw new Error(`The Replay service returned invalid JSON for ${label}.`); }
}

/** Mint a connector session for the selected demo; 404 means no tape. */
export async function fetchReplayUimSession(
  replayId: string | null, signal?: AbortSignal
): Promise<ReplayUimSession> {
  const response = await fetch("/api/v1/uim/notifier-token", {
    method: "POST",
    credentials: "same-origin",
    signal: signal ?? null,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(replayId ? { replayId } : {}),
  });
  if (!response.ok) throw new Error(`notifier-token failed: HTTP ${response.status}`);
  return parseSession(await readJson(response, "the UI-module session"));
}

/** The tape cursor; also the capability probe — 404 means no UIM runtime. */
export async function fetchReplayUimStatus(
  replayId: string | null, signal?: AbortSignal
): Promise<ReplayUimStatus> {
  const query = replayId ? `?replayId=${encodeURIComponent(replayId)}` : "";
  const response = await fetch(`/api/replay/uim/status${query}`, {
    credentials: "same-origin",
    signal: signal ?? null,
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`replay status failed: HTTP ${response.status}`);
  return parseStatus(await readJson(response, "the UI-module status"));
}

export type ReplayUimAction = "play" | "pause" | "seek" | "restart";

export async function replayUimControl(
  action: ReplayUimAction, replayId: string | null, step?: number, signal?: AbortSignal
): Promise<ReplayUimStatus> {
  const body: Record<string, unknown> = {};
  if (replayId) body.replayId = replayId;
  if (step !== undefined) body.step = step;
  const response = await fetch(`/api/replay/uim/${action}`, {
    method: "POST",
    credentials: "same-origin",
    signal: signal ?? null,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`replay ${action} failed: HTTP ${response.status}`);
  return parseStatus(await readJson(response, `the ${action} response`));
}
