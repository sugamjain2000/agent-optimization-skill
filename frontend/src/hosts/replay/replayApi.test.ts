import { readFileSync } from "node:fs";
import { afterEach, expect, test, vi } from "vitest";
import { loadReplayArtifact, loadReplayLibrary, type ReplayPackage } from "./replayApi";

const recording = JSON.parse(readFileSync("../demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json", "utf8"));
const artifactId = "a".repeat(64);
const descriptor: ReplayPackage = {
  schemaVersion: 1, packageId: recording.package, displayName: "Selected story", initialPosition: -1,
  recordingUrl: "/api/replay/recording", artifactId, customerCard: { fields: [], activity: [] },
  disclaimer: "Scripted demo", sourceKind: "recording",
};
function response(body: unknown, id = artifactId) {
  return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "ETag": `"${id}"`, "X-Replay-Artifact-Id": id } });
}
afterEach(() => vi.unstubAllGlobals());

test("validates the selected immutable artifact using only the two fixed Replay endpoints", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(response(descriptor)).mockResolvedValueOnce(response(recording));
  vi.stubGlobal("fetch", fetcher);
  const signal = new AbortController().signal;
  const result = await loadReplayArtifact(signal);
  expect(result.script.checkpoints).toHaveLength(recording.checkpoints.length);
  expect(result.descriptor.initialPosition).toBe(-1);
  expect(fetcher.mock.calls.map(call => call[0])).toEqual(["/api/replay/package", "/api/replay/recording"]);
  expect(fetcher.mock.calls.every(call => call[1].signal === signal && call[1].redirect === "error")).toBe(true);
});

test.each([
  ["provider URL", { ...descriptor, recordingUrl: "https://dialogflow.googleapis.com/recording" }],
  ["invalid customer", { ...descriptor, customerCard: { fields: [{ label: "name" }], activity: [] } }],
  ["missing identity", { ...descriptor, artifactId: undefined }],
])("rejects %s before requesting a recording", async (_name, body) => {
  const fetcher = vi.fn().mockResolvedValue(response(body));
  vi.stubGlobal("fetch", fetcher);
  await expect(loadReplayArtifact(new AbortController().signal)).rejects.toThrow("invalid package descriptor");
  expect(fetcher).toHaveBeenCalledTimes(1);
});

test.each([
  ["changed artifact", recording, "b".repeat(64), "changed while loading"],
  ["different package", { ...recording, package: "other" }, artifactId, "does not belong"],
  ["malformed event", { ...recording, events: [{ ...recording.events[0], kind: "invalid.kind" }] }, artifactId, "Recording:"],
  ["export skeleton", { ...recording, checkpoints: [] }, artifactId, "no checkpoints"],
])("rejects %s before producing a player", async (_name, body, id, message) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response(descriptor)).mockResolvedValueOnce(response(body, id)));
  await expect(loadReplayArtifact(new AbortController().signal)).rejects.toThrow(message);
});

test.each(["package", "recording"])("malformed %s JSON reports a fixed message without response contents", async stage => {
  const malformed = new Response("private-response-content", { headers: { ETag: `"${artifactId}"`, "X-Replay-Artifact-Id": artifactId } });
  const fetcher = stage === "package" ? vi.fn().mockResolvedValue(malformed) : vi.fn().mockResolvedValueOnce(response(descriptor)).mockResolvedValueOnce(malformed);
  vi.stubGlobal("fetch", fetcher);
  await expect(loadReplayArtifact(new AbortController().signal)).rejects.toThrow(`The Replay service returned invalid JSON for the ${stage}. Retry loading the selected recording.`);
});

const replayId = "7c247a38-b461-42d0-8115-a92ef8139e41";
const demo = { replayId, packageId: descriptor.packageId, displayName: descriptor.displayName,
  packageUrl: `/api/replay/demos/${replayId}/package`, artifactId };

test("loads an immutable library and binds selection to its UUID and artifact", async () => {
  const library = { schemaVersion: 1, defaultReplayId: replayId, demos: [demo] };
  const fetcher = vi.fn().mockResolvedValueOnce(response(library))
    .mockResolvedValueOnce(response({ ...descriptor, replayId, recordingUrl: `/api/replay/demos/${replayId}/recording` }))
    .mockResolvedValueOnce(response(recording));
  vi.stubGlobal("fetch", fetcher);
  const signal = new AbortController().signal;
  const loaded = await loadReplayLibrary(signal);
  const selected = await loadReplayArtifact(signal, loaded.demos[0]);
  expect(selected.descriptor.replayId).toBe(replayId);
  expect(fetcher.mock.calls.map(call => call[0])).toEqual([
    "/api/replay/library", demo.packageUrl, `/api/replay/demos/${replayId}/recording`,
  ]);
});

test.each([
  { schemaVersion: 1, defaultReplayId: replayId, demos: [{ ...demo, packageUrl: "https://example.com/private" }] },
  { schemaVersion: 1, defaultReplayId: replayId, demos: [demo, demo] },
  { schemaVersion: 1, defaultReplayId: "missing", demos: [demo] },
])("rejects invalid library references before selecting content", async library => {
  const fetcher = vi.fn().mockResolvedValue(response(library)); vi.stubGlobal("fetch", fetcher);
  await expect(loadReplayLibrary(new AbortController().signal)).rejects.toThrow("invalid demo library");
  expect(fetcher).toHaveBeenCalledTimes(1);
});

test("rejects a changed catalog artifact before loading its recording", async () => {
  const fetcher = vi.fn().mockResolvedValue(response({ ...descriptor, replayId,
    recordingUrl: `/api/replay/demos/${replayId}/recording` })); vi.stubGlobal("fetch", fetcher);
  await expect(loadReplayArtifact(new AbortController().signal, { ...demo, artifactId: "b".repeat(64) }))
    .rejects.toThrow("changed while loading");
  expect(fetcher).toHaveBeenCalledTimes(1);
});

test("default alias supports a saved UUID descriptor without catalog selection", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(response({ ...descriptor, replayId,
    recordingUrl: `/api/replay/demos/${replayId}/recording` })).mockResolvedValueOnce(response(recording));
  vi.stubGlobal("fetch", fetcher);
  expect((await loadReplayArtifact(new AbortController().signal)).descriptor.replayId).toBe(replayId);
  expect(fetcher.mock.calls.map(call => call[0])).toEqual(["/api/replay/package", `/api/replay/demos/${replayId}/recording`]);
});
