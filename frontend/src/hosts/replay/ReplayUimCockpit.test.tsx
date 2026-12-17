import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { guidedDemoScript } from "../guided/testFixtures";
import { ReplayUimCockpit } from "./ReplayUimCockpit";
import type { ReplayArtifact } from "./replayApi";
import {
  fetchReplayUimSession,
  fetchReplayUimStatus,
  replayUimControl,
} from "./uimApi";

const mounts: { options: Record<string, unknown>; host: { dispose: () => void; update: (patch: unknown) => void } }[] = [];

vi.mock("@gecx/companion-kit/uim", () => ({
  mountUim: vi.fn((_root: HTMLElement, options: Record<string, unknown>) => {
    const host = { dispose: vi.fn(), update: vi.fn() };
    mounts.push({ options, host });
    (options.onStatus as ((status: string, error: string | null) => void) | undefined)?.("ready", null);
    return host;
  }),
}));

vi.mock("./uimApi", () => ({
  fetchReplayUimSession: vi.fn(),
  fetchReplayUimStatus: vi.fn(),
  replayUimControl: vi.fn(),
}));

const REPLAY_ID = "cb5a4a73-c8f9-41e2-991b-e7a840c3b545";

const SESSION = {
  token: "jwt-token",
  conversationProfile: "projects/replay/locations/global/conversationProfiles/replay-profile",
  standbyConversation: "projects/replay/locations/global/conversations/standby",
  conversation: "projects/replay/locations/global/conversations/replay-pack",
};

const STATUS = {
  conversation: SESSION.conversation,
  step: 3,
  total: 30,
  playing: false,
  finished: false,
  beats: [
    { step: 1, title: "Opening" },
    { step: 3, title: "Guidance" },
    { step: 8, title: "Wrap" },
  ],
};

const artifact: ReplayArtifact = { descriptor: {
  schemaVersion: 1, packageId: "cymbal-health", displayName: "Cymbal Air", replayId: REPLAY_ID, initialPosition: 0,
  recordingUrl: "/api/replay/recording", artifactId: "a".repeat(64),
  customerCard: { fields: [{ label: "Customer", value: "Replay customer" }], activity: [] },
  disclaimer: "Scripted fictional replay.", sourceKind: "authored",
}, script: guidedDemoScript };

function renderSurface() {
  return render(<ReplayUimCockpit artifact={artifact} header={<header>Agent Assist</header>} />);
}

beforeEach(() => {
  mounts.length = 0;
  vi.mocked(fetchReplayUimSession).mockResolvedValue(SESSION);
  vi.mocked(fetchReplayUimStatus).mockResolvedValue(STATUS);
  // A seek lands the cursor on its target so the transcript fold does not
  // chase back onto the tape's previous position.
  vi.mocked(replayUimControl).mockImplementation((_action, _replayId, step) =>
    Promise.resolve({ ...STATUS, step: step ?? STATUS.step }));
});
afterEach(() => vi.resetAllMocks());

test("mounts the real module inside the cockpit's assist column", async () => {
  renderSurface();
  await waitFor(() => expect(mounts).toHaveLength(1));
  expect(fetchReplayUimSession).toHaveBeenCalledWith(REPLAY_ID, expect.any(AbortSignal));
  expect(mounts[0]!.options).toMatchObject({
    conversationProfileName: SESSION.conversationProfile,
    notifierToken: SESSION.token,
    conversationName: SESSION.conversation,
    channel: "voice",
  });
  // The cockpit frame stays: CRM left, transcript centre, transport controls.
  expect(screen.getByText("Replay customer")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Advance" })).toBeInTheDocument();
});

test("advance and back move the checkpoint fold and the tape together", async () => {
  renderSurface();
  await screen.findByRole("button", { name: "Advance" });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Advance" }), { detail: 0 }); });
  // Checkpoint 1 ↔ tape beat 1: the cursor lands at the beat's end (the
  // next beat's start) so the module has delivered the beat's content.
  expect(replayUimControl).toHaveBeenCalledWith("seek", REPLAY_ID, 8);
  await screen.findByText("Step 2 of 11");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Back" })); });
  expect(replayUimControl).toHaveBeenCalledWith("seek", REPLAY_ID, 3);
});

test("tape transport plays and restarts from the call controls", async () => {
  renderSurface();
  await screen.findByRole("button", { name: "Advance" });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Play tape", hidden: true })); });
  expect(replayUimControl).toHaveBeenCalledWith("play", REPLAY_ID, undefined);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Restart", hidden: true })); });
  // initialPosition 0 restarts at the opening boundary: beat 0 delivered.
  expect(replayUimControl).toHaveBeenCalledWith("seek", REPLAY_ID, 3);
});

test("a pack folded open at checkpoint 0 pulls the fresh tape to the same boundary", async () => {
  vi.mocked(fetchReplayUimStatus).mockResolvedValue({ ...STATUS, step: 0 });
  renderSurface();
  await screen.findByRole("button", { name: "Advance" });
  await waitFor(() => expect(replayUimControl).toHaveBeenCalledWith("seek", REPLAY_ID, 3));
});

test("a remount response remounts the module with a fresh session", async () => {
  vi.mocked(replayUimControl).mockResolvedValue({ ...STATUS, step: 1, remount: true });
  renderSurface();
  await waitFor(() => expect(mounts).toHaveLength(1));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Advance" }), { detail: 0 }); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Back" })); });
  await waitFor(() => expect(mounts).toHaveLength(2));
  expect(mounts[0]!.host.dispose).toHaveBeenCalled();
});

test("a session failure surfaces inside the assist column while the cockpit renders", async () => {
  vi.mocked(fetchReplayUimSession).mockRejectedValue(new Error("notifier-token failed: HTTP 404"));
  renderSurface();
  expect(await screen.findByRole("alert")).toHaveTextContent("notifier-token failed");
  expect(mounts).toHaveLength(0);
  expect(screen.getByText("Replay customer")).toBeInTheDocument();
});

test("a tape cursor ahead walks the transcript checkpoint-by-checkpoint to catch up", async () => {
  // The whole tape is delivered: the fold walks from 0 to the last
  // checkpoint even though the tape is no longer playing.
  vi.mocked(fetchReplayUimStatus).mockResolvedValue({ ...STATUS, step: 30, finished: true });
  renderSurface();
  await waitFor(() => expect(screen.getByText("Step 3 of 11")).toBeInTheDocument());
});

test("a paused seek's stale poll cannot walk the transcript back", async () => {
  // Advance commits checkpoint 1 immediately and the seek stays pending;
  // every status poll dispatched while it is outstanding carries the
  // pre-seek cursor. When those responses land after the seek's own
  // answer, the fold must not regress to the tape's old position.
  let resolveSeek: ((status: typeof STATUS) => void) | undefined;
  const stalePolls: ((status: typeof STATUS) => void)[] = [];
  let seekDone = false;
  let polls = 0;
  vi.mocked(replayUimControl).mockImplementation(
    () => new Promise(resolve => { resolveSeek = resolve; }));
  vi.mocked(fetchReplayUimStatus).mockImplementation(() => {
    polls += 1;
    if (polls === 1 || seekDone) return Promise.resolve(seekDone ? { ...STATUS, step: 8 } : STATUS);
    return new Promise(resolve => stalePolls.push(resolve));
  });
  renderSurface();
  await screen.findByRole("button", { name: "Advance" });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Advance" }), { detail: 0 }); });
  await screen.findByText("Step 2 of 11");
  await waitFor(() => expect(stalePolls.length).toBeGreaterThan(0), { timeout: 3000 });
  await act(async () => { resolveSeek?.({ ...STATUS, step: 8 }); seekDone = true; });
  await act(async () => { stalePolls.forEach(resolve => resolve(STATUS)); });
  expect(screen.getByText("Step 2 of 11")).toBeInTheDocument();
});

test("a mid-beat tape cursor holds the transcript at the last completed beat", async () => {
  // step 5 sits inside beat 1 (steps 3–7): beat 0 is complete, beat 1 is not.
  vi.mocked(fetchReplayUimStatus).mockResolvedValue({ ...STATUS, step: 5 });
  renderSurface();
  await waitFor(() => expect(screen.getByText("Step 1 of 11")).toBeInTheDocument());
  expect(screen.queryByText("Step 2 of 11")).not.toBeInTheDocument();
});
