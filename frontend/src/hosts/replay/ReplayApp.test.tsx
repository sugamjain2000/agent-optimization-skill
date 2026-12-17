import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { guidedDemoScript } from "../guided/testFixtures";
import { ReplayApp } from "./ReplayApp";
import { loadReplayArtifact, loadReplayLibrary, type ReplayArtifact } from "./replayApi";
import { fetchReplayUimStatus } from "./uimApi";
import { storeCompanionUi } from "../../cockpit/assist/companionUi";

vi.mock("./replayApi", () => ({ loadReplayArtifact: vi.fn(), loadReplayLibrary: vi.fn() }));
vi.mock("./uimApi", () => ({
  fetchReplayUimSession: vi.fn().mockRejectedValue(new Error("no uim runtime")),
  fetchReplayUimStatus: vi.fn().mockRejectedValue(new Error("no uim runtime")),
  replayUimControl: vi.fn(),
}));
const artifact: ReplayArtifact = { descriptor: {
  schemaVersion: 1, packageId: "cymbal-health", displayName: "Selected authored story", initialPosition: -1,
  recordingUrl: "/api/replay/recording", artifactId: "a".repeat(64), customerCard: { fields: [{ label: "Customer", value: "Replay customer" }], activity: [] },
  disclaimer: "Scripted demonstration", sourceKind: "authored",
}, script: guidedDemoScript };
beforeEach(() => {
  // These tests exercise the React surface: pin the companion-ui
  // permutation through the resolver's persisted-operator tier.
  storeCompanionUi("react");
  vi.mocked(loadReplayLibrary).mockResolvedValue({ schemaVersion: 1, defaultReplayId: null,
  demos: [{ replayId: null, packageId: artifact.descriptor.packageId, displayName: artifact.descriptor.displayName,
    packageUrl: "/api/replay/package", artifactId: artifact.descriptor.artifactId }] });
  vi.mocked(fetchReplayUimStatus).mockRejectedValue(new Error("no uim runtime")); });
afterEach(() => { window.localStorage.clear(); vi.useRealTimers(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

test("on the UIM permutation a missing replay runtime fails closed rather than swapping renderers", async () => {
  storeCompanionUi("uim");
  vi.mocked(loadReplayArtifact).mockResolvedValue(artifact);
  render(<ReplayApp />);
  expect(await screen.findByRole("alert")).toHaveTextContent("replay runtime is not composed");
  expect(screen.queryByRole("button", { name: "Advance" })).not.toBeInTheDocument();
  expect(fetchReplayUimStatus).toHaveBeenCalled();
});

test("opens explicit context before the first beat, then supports keyboard navigation and restart without live fetch", async () => {
  vi.mocked(loadReplayArtifact).mockResolvedValue(artifact);
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  render(<ReplayApp />);
  expect(await screen.findByRole("heading", { name: "Agent Assist", level: 1 })).toBeInTheDocument();
  expect(screen.getByText("Replay customer")).toBeInTheDocument();
  expect(screen.getByText("Opening context")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Advance" }), { detail: 0 });
  expect(screen.getByText("Step 1 of 11")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Restart" }));
  expect(screen.getByText("Opening context")).toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
});

test("a visible loading failure retries the selected artifact with no live fallback", async () => {
  vi.mocked(loadReplayArtifact).mockRejectedValueOnce(new Error("Replay service unavailable")).mockResolvedValueOnce(artifact);
  render(<ReplayApp />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Replay service unavailable");
  expect(screen.queryByRole("button", { name: "Advance" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry Replay loading" }));
  expect(await screen.findByText("Opening context")).toBeInTheDocument();
  expect(loadReplayArtifact).toHaveBeenCalledTimes(2);
});

test("unmount aborts the load and ignores its late result", async () => {
  let resolve!: (value: ReplayArtifact) => void;
  vi.mocked(loadReplayArtifact).mockImplementation(() => new Promise(done => { resolve = done; }));
  const { unmount } = render(<ReplayApp />);
  await waitFor(() => expect(loadReplayArtifact).toHaveBeenCalledTimes(1));
  const signal = vi.mocked(loadReplayLibrary).mock.calls[0]![0];
  unmount();
  expect(signal.aborted).toBe(true);
  resolve(artifact);
  await waitFor(() => expect(screen.queryByText("Replay customer")).not.toBeInTheDocument());
});

test("a stalled service times out visibly and ignores a response after the deadline", async () => {
  vi.useFakeTimers();
  let resolve!: (value: ReplayArtifact) => void;
  vi.mocked(loadReplayArtifact).mockImplementation(() => new Promise(done => { resolve = done; }));
  render(<ReplayApp />);
  await act(async () => { await Promise.resolve(); });
  act(() => vi.advanceTimersByTime(30_000));
  expect(screen.getByRole("alert")).toHaveTextContent("did not respond in time");
  expect(vi.mocked(loadReplayArtifact).mock.calls[0]![0].aborted).toBe(true);
  await act(async () => resolve(artifact));
  expect(screen.queryByText("Replay customer")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry Replay loading" })).toBeEnabled();
});

test("switching demos unmounts the old story before the new artifact resolves", async () => {
  const a = "cb5a4a73-c8f9-41e2-991b-e7a840c3b545";
  const b = "cff3b3dd-3418-47ba-91c0-b6ea0e01a548";
  vi.mocked(loadReplayLibrary).mockResolvedValue({ schemaVersion: 1, defaultReplayId: a,
    demos: [a, b].map((replayId, index) => ({ replayId, packageId: `demo-${index}`, displayName: `Demo ${index}`,
      packageUrl: `/api/replay/demos/${replayId}/package`, artifactId: artifact.descriptor.artifactId })) });
  let complete!: (value: ReplayArtifact) => void;
  vi.mocked(loadReplayArtifact).mockResolvedValueOnce({ ...artifact, descriptor: { ...artifact.descriptor, replayId: a } })
    .mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }));
  render(<ReplayApp />);
  await screen.findByText("Replay customer");
  fireEvent.click(screen.getByRole("button", { name: "Advance" }));
  fireEvent.change(screen.getByLabelText("Replay demo"), { target: { value: b } });
  expect(screen.queryByText("Replay customer")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Advance" })).not.toBeInTheDocument();
  await waitFor(() => expect(loadReplayArtifact).toHaveBeenCalledTimes(2));
  await act(async () => complete({ ...artifact, descriptor: { ...artifact.descriptor, replayId: b,
    artifactId: "b".repeat(64), customerCard: { fields: [{ label: "Customer", value: "Second customer" }], activity: [] } } }));
  expect(screen.getByText("Second customer")).toBeInTheDocument();
  expect(screen.getByText("Opening context")).toBeInTheDocument();
  expect(screen.getByLabelText("Replay demo")).toHaveValue(b);
});

test("a failed demo load can select another demo without retaining the failed customer's state", async () => {
  const ids = ["cb5a4a73-c8f9-41e2-991b-e7a840c3b545", "cff3b3dd-3418-47ba-91c0-b6ea0e01a548"];
  vi.mocked(loadReplayLibrary).mockResolvedValue({ schemaVersion: 1, defaultReplayId: ids[0]!,
    demos: ids.map((replayId, index) => ({ replayId, packageId: `demo-${index}`, displayName: `Demo ${index}`,
      packageUrl: `/api/replay/demos/${replayId}/package`, artifactId: artifact.descriptor.artifactId })) });
  vi.mocked(loadReplayArtifact).mockRejectedValueOnce(new Error("Selected artifact unavailable"))
    .mockResolvedValueOnce({ ...artifact, descriptor: { ...artifact.descriptor, replayId: ids[1]! } });
  render(<ReplayApp />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Selected artifact unavailable");
  expect(screen.queryByText("Replay customer")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Replay demo"), { target: { value: ids[1] } });
  expect(await screen.findByText("Replay customer")).toBeInTheDocument();
  expect(screen.getByText("Opening context")).toBeInTheDocument();
  expect(screen.getByLabelText("Replay demo")).toHaveValue(ids[1]);
  expect(loadReplayLibrary).toHaveBeenCalledTimes(1);
});
