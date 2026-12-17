import type { PresentationTrack } from "./presentation/types";
import { parsePresentation } from "./presentation/validation";
import { validateRecording } from "@gecx/companion-kit/replay";
import type { CustomerContext } from "../../cockpit/crm/CrmPanelView";
import { compileRecording, type GuidedDemoScript } from "../../demo-mode/recordingScript";

export interface ReplayPackage {
  schemaVersion: 1;
  packageId: string;
  displayName: string;
  description?: string;
  initialPosition: -1 | 0;
  recordingUrl: string;
  replayId?: string;
  presentation?: PresentationTrack;
  artifactId: string;
  customerCard: CustomerContext;
  disclaimer?: string | null;
  sourceKind: "authored" | "recording";
  welcome?: { title: string; description: string };
}

export interface ReplayArtifact {
  descriptor: ReplayPackage;
  script: GuidedDemoScript;
}

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonempty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const artifactPattern = /^[a-f0-9]{64}$/;

export interface ReplayLibraryItem {
  replayId: string | null;
  packageId: string;
  displayName: string;
  packageUrl: string;
  artifactId: string;
}
export interface ReplayLibrary { schemaVersion: 1; defaultReplayId: string | null; demos: ReplayLibraryItem[] }

function packageUrl(id: string | null): string { return id ? `/api/replay/demos/${id}/package` : "/api/replay/package"; }
function recordingUrl(id: string | null): string { return id ? `/api/replay/demos/${id}/recording` : "/api/replay/recording"; }

function parsePackage(value: unknown, selected?: ReplayLibraryItem): ReplayPackage {
  if (!object(value) || value.schemaVersion !== 1 || !nonempty(value.packageId) || !nonempty(value.displayName)
    || (value.initialPosition !== -1 && value.initialPosition !== 0) || value.recordingUrl !== recordingUrl(selected ? selected.replayId : typeof value.replayId === "string" ? value.replayId : null)
    || (value.replayId !== undefined && (typeof value.replayId !== "string" || !uuid.test(value.replayId)))
    || (value.presentation !== undefined && value.replayId === undefined)
    || typeof value.artifactId !== "string" || !/^[a-f0-9]{64}$/.test(value.artifactId)
    || (value.sourceKind !== "authored" && value.sourceKind !== "recording")
    || (value.disclaimer !== undefined && value.disclaimer !== null && typeof value.disclaimer !== "string")
    || (value.description !== undefined && typeof value.description !== "string")
    || !object(value.customerCard) || !Array.isArray(value.customerCard.fields) || !Array.isArray(value.customerCard.activity)
    || !value.customerCard.fields.every(field => object(field) && nonempty(field.label) && typeof field.value === "string")
    || !value.customerCard.activity.every(item => typeof item === "string")
    || (value.welcome !== undefined && (!object(value.welcome) || !nonempty(value.welcome.title) || typeof value.welcome.description !== "string"))) {
    throw new Error("The Replay service returned an invalid package descriptor.");
  }
  return value as unknown as ReplayPackage;
}

async function get(url: string, signal: AbortSignal): Promise<Response> {
  const response = await fetch(url, { signal, cache: "no-store", credentials: "same-origin", redirect: "error" });
  if (!response.ok) throw new Error(`The Replay service could not load ${url.endsWith("package") ? "the selected package" : "the recording"} (HTTP ${response.status}).`);
  return response;
}

function requireArtifact(response: Response, id: string) {
  if (response.headers.get("X-Replay-Artifact-Id") !== id || response.headers.get("ETag") !== `"${id}"`) {
    throw new Error("The selected Replay artifact changed while loading. Retry to load one complete version.");
  }
}

async function readJson(response: Response, label: string): Promise<unknown> {
  try { return await response.json(); }
  catch { throw new Error(`The Replay service returned invalid JSON for ${label}. Retry loading the selected recording.`); }
}

/** Fixed, same-origin Replay endpoints only. Validation completes before a player exists. */
export async function loadReplayArtifact(signal: AbortSignal, selected?: ReplayLibraryItem): Promise<ReplayArtifact> {
  if (selected && (selected.replayId !== null && !uuid.test(selected.replayId) || selected.packageUrl !== packageUrl(selected.replayId))) throw new Error("The Replay service returned an invalid demo library.");
  const packageResponse = await get(selected?.packageUrl ?? "/api/replay/package", signal);
  const descriptor = parsePackage(await readJson(packageResponse, "the package"), selected);
  if (selected && (descriptor.artifactId !== selected.artifactId || descriptor.packageId !== selected.packageId || (descriptor.replayId ?? null) !== selected.replayId)) {
    throw new Error("The selected Replay artifact changed while loading. Retry to load one complete version.");
  }
  requireArtifact(packageResponse, descriptor.artifactId);
  const recordingResponse = await get(descriptor.recordingUrl, signal);
  requireArtifact(recordingResponse, descriptor.artifactId);
  const recording = validateRecording(await readJson(recordingResponse, "the recording"));
  if (recording.package !== descriptor.packageId) throw new Error("The Replay recording does not belong to the selected package.");
  const script = compileRecording(recording);
  if (descriptor.presentation !== undefined) descriptor.presentation = parsePresentation(descriptor.presentation, script);
  return { descriptor, script };
}

/** Read-only discovery; no request can change another browser's selected demo. */
export async function loadReplayLibrary(signal: AbortSignal): Promise<ReplayLibrary> {
  const response = await get("/api/replay/library", signal);
  const value = await readJson(response, "the demo library");
  const invalid = () => new Error("The Replay service returned an invalid demo library.");
  if (!object(value) || value.schemaVersion !== 1 || !Array.isArray(value.demos) || !value.demos.length || value.demos.length > 100) throw invalid();
  const ids = new Set<string | null>();
  const packages = new Set<string>();
  const demos = value.demos.map((item: unknown): ReplayLibraryItem => {
    if (!object(item) || !(item.replayId === null || typeof item.replayId === "string" && uuid.test(item.replayId))
      || !nonempty(item.packageId) || !nonempty(item.displayName) || !nonempty(item.artifactId) || !artifactPattern.test(item.artifactId)
      || item.packageUrl !== packageUrl(item.replayId) || ids.has(item.replayId) || packages.has(item.packageId)) throw invalid();
    ids.add(item.replayId); packages.add(item.packageId);
    return item as unknown as ReplayLibraryItem;
  });
  if (!(value.defaultReplayId === null || typeof value.defaultReplayId === "string") || !ids.has(value.defaultReplayId)) throw invalid();
  if (ids.has(null) && demos.length !== 1) throw invalid();
  return { schemaVersion: 1, defaultReplayId: value.defaultReplayId, demos };
}
