import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import { guidedDemoScript } from "../../guided/testFixtures";
import { eligiblePresentationApprovals, presentationFrame } from "./playback";
import { parsePresentation } from "./validation";
import { usePresentationPlayback } from "./usePresentationPlayback";
import { PresentationControls } from "./PresentationControls";
import { foldPresentationActions } from "../../../cockpit/assist/presentation-actions";
import type { PresentationTrack } from "./types";
const source = guidedDemoScript.checkpoints.flatMap(checkpoint => checkpoint.events);
const caller = source.find(event => event.payload.type === "human_message" && event.payload.authorRole === "end_user")!;
const agent = source.find(event => event.payload.type === "human_message" && event.payload.authorRole === "human_agent")!;
const message = agent.payload;
if (message.type !== "human_message") throw new Error("Missing fixture agent");
const script: GuidedDemoScript = { packageId: "test", golden: null, checkpoints: [
  { id: "one", title: "Caller", target: { surface: "transcript" }, events: [{ ...caller, sequence: 1 }] },
  { id: "two", title: "Agent", target: { surface: "transcript" }, events: [{ ...agent, sequence: 2 }] },
] };
const track: PresentationTrack = { schemaVersion: 1, beats: [
  { checkpointId: "one", durationMs: 600, cues: [{ atMs: 100, kind: "reveal", throughSequence: 1 }] },
  { checkpointId: "two", durationMs: 1000, cues: [{ atMs: 100, kind: "draft", messageId: message.messageId, text: message.text }, { atMs: 500, kind: "send", messageId: message.messageId }, { atMs: 750, kind: "reveal", throughSequence: 2 }] },
] };
beforeEach(() => vi.useFakeTimers());
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });
test("later checkpoints retain inspection state without repeating an expired interaction", () => {
  const timing: PresentationTrack = { ...track, beats: [
    { ...track.beats[0]!, cues: [...track.beats[0]!.cues, { atMs: 200, kind: "action", action: { kind: "expand", target: "guidance" } }] },
    track.beats[1]!,
  ] };
  const stateAt = (beat: number) => foldPresentationActions(presentationFrame(script, timing, beat, 300).actions);
  expect(stateAt(0).action).toMatchObject({ kind: "expand", target: "guidance" });
  expect(stateAt(1).expanded).toContain("guidance");
  expect(stateAt(1).action).toBeUndefined();
  expect(stateAt(0).action).toMatchObject({ kind: "expand", target: "guidance" });
});
test("draft/send are transient; canonical commit happens once at reveal and survives seek", () => {
  const original = JSON.stringify(script);
  expect(presentationFrame(script, track, -1, 0).events).toHaveLength(0);
  expect(presentationFrame(script, track, 1, 300).draft?.text).toBe(message.text);
  const sending = presentationFrame(script, track, 1, 600);
  expect(sending.sentMessageId).toBe(message.messageId);
  expect(sending.draft?.text).toBe(message.text);
  expect(sending.chrome.transcript).toHaveLength(1);
  const done = presentationFrame(script, track, 1, 800);
  expect(done.draft).toBeNull(); expect(done.sentMessageId).toBeNull();
  expect(done.chrome.transcript).toHaveLength(2);
  expect(presentationFrame(script, track, 1, 800)).toEqual(done);
  expect(JSON.stringify(script)).toBe(original);
});
test("pause and background consume no playback time or delayed sends", () => {
  const { result } = renderHook(() => usePresentationPlayback(script, track));
  act(() => result.current.seek(1, 200, true));
  act(() => vi.advanceTimersByTime(160));
  act(() => result.current.pause());
  const paused = result.current.elapsedMs;
  act(() => vi.advanceTimersByTime(60_000));
  expect(result.current.elapsedMs).toBe(paused);
  expect(result.current.draft?.text).toBe(message.text);
  act(() => result.current.next());
  vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  act(() => document.dispatchEvent(new Event("visibilitychange")));
  act(() => vi.advanceTimersByTime(60_000));
  expect(result.current.playing).toBe(false); expect(result.current.elapsedMs).toBe(paused);
});
test("seek cancels stale callbacks and reconstructs draft/send state after rapid restart", () => {
  const { result } = renderHook(() => usePresentationPlayback(script, track));
  act(() => result.current.seek(1, 200, true));
  act(() => result.current.restart());
  act(() => vi.advanceTimersByTime(5000));
  expect(result.current.beatIndex).toBe(-1); expect(result.current.events).toHaveLength(0); expect(result.current.draft).toBeNull();
  act(() => result.current.seek(1, 600)); expect(result.current.sentMessageId).toBe(message.messageId);
  act(() => result.current.seek(1, 800)); expect(result.current.events).toHaveLength(2);
  act(() => result.current.seek(1, 200)); expect(result.current.events).toHaveLength(1); expect(result.current.draft?.text).toBe(message.text);
});
test("replacement clears prefix and drafts atomically; module readiness blocks time", () => {
  const { result, rerender } = renderHook(({ currentScript }) => usePresentationPlayback(currentScript, track), { initialProps: { currentScript: script } });
  act(() => result.current.seek(1, 200, true)); act(() => result.current.setReady(false));
  act(() => vi.advanceTimersByTime(5000)); expect(result.current.elapsedMs).toBe(200);
  rerender({ currentScript: { ...script, packageId: "second" } });
  expect(result.current.beatIndex).toBe(-1); expect(result.current.draft).toBeNull(); expect(result.current.playing).toBe(false); expect(result.current.events).toHaveLength(0);
});
test("strict descriptor validation rejects changed draft text, reordered cues and selectors", () => {
  expect(parsePresentation(track, script)).toEqual(track);
  const changed = structuredClone(track);
  changed.beats[1]!.cues[0] = { atMs: 100, kind: "draft", messageId: message.messageId, text: "Altered" };
  expect(() => parsePresentation(changed, script)).toThrow("does not match");
  expect(() => parsePresentation({ ...track, selector: "body" }, script)).toThrow();
  const outOfOrder = structuredClone(track); outOfOrder.beats[1]!.cues.reverse();
  expect(() => parsePresentation(outOfOrder, script)).toThrow();
});
test("controls support keyboard without hijacking input; stable UUID copy and demo choice", async () => {
  const copy = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: copy } });
  const select = vi.fn(); const id = "6f1d83c2-2ca0-4cc0-97d7-cb667dfc8495";
  function Host() {
    const playback = usePresentationPlayback(script, track);
    return <><input aria-label="Inspection field" /><PresentationControls playback={playback} replayId={id} displayName="First" onSelectDemo={select} demoItems={[{ replayId: id, displayName: "First" }, { replayId: "second", displayName: "Second" }]} /><span data-testid="position">{playback.beatIndex}</span></>;
  }
  render(<Host />);
  expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
  fireEvent.keyDown(screen.getByRole("textbox"), { key: "ArrowRight" }); expect(screen.getByTestId("position")).toHaveTextContent("-1");
  fireEvent.keyDown(window, { key: "ArrowRight" }); expect(screen.getByTestId("position")).toHaveTextContent("0");
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: /^(Play|Pause)$/ })).toBeNull();
  fireEvent.keyDown(window, { key: " ", code: "Space" }); expect(screen.getByTestId("position")).toHaveTextContent("0");
  fireEvent.click(screen.getByLabelText("Replay options"));
  await act(async () => fireEvent.click(screen.getByRole("button", { name: `Copy replay UUID ${id}` })));
  expect(copy).toHaveBeenCalledWith(id);
  fireEvent.change(screen.getByRole("combobox", { name: "Replay demo" }), { target: { value: "second" } });
  expect(select).toHaveBeenCalledWith("second"); expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
});

test("Next plays exactly one beat at a time", () => {
  const { result } = renderHook(() => usePresentationPlayback(script, track));
  act(() => result.current.next());
  for (let i = 0; i < 20; i++) act(() => vi.advanceTimersByTime(40));
  expect(result.current.beatIndex).toBe(0);
  expect(result.current.playing).toBe(false);
  expect(result.current.events).toHaveLength(1);
  act(() => result.current.next());
  for (let i = 0; i < 30; i++) act(() => vi.advanceTimersByTime(40));
  expect(result.current.beatIndex).toBe(1);
  expect(result.current.playing).toBe(false);
  expect(result.current.events).toHaveLength(2);
});

// The reported click-through: a caller turn, an agent reply that drafts and
// sends, then the caller's following request.
const conversation: GuidedDemoScript = { ...script, checkpoints: [...script.checkpoints,
  { id: "three", title: "Caller follow-up", target: { surface: "transcript" }, events: [{ ...caller, sequence: 3, eventId: "follow-up", payload: { type: "human_message", messageId: "follow-up", text: "One more question about that.", authorRole: "end_user" } }] },
] };
const conversationTrack: PresentationTrack = { schemaVersion: 1, beats: [...track.beats, { checkpointId: "three", durationMs: 600, cues: [{ atMs: 100, kind: "reveal", throughSequence: 3 }] }] };
const tick = (count = 1) => { for (let i = 0; i < count; i++) act(() => vi.advanceTimersByTime(40)); };
/** Longer than any beat here, so playback that failed to stop would reach the next beat. */
const settle = () => tick(50);
function ConversationHost() {
  const playback = usePresentationPlayback(conversation, conversationTrack);
  return <><PresentationControls playback={playback} replayId="6f1d83c2-2ca0-4cc0-97d7-cb667dfc8495" displayName="Conversation" />
    <output aria-label="Beat">{playback.beatIndex}</output><output aria-label="Messages">{playback.chrome.transcript.length}</output></>;
}

test("Next is ignored while a beat animates", () => {
  const { result } = renderHook(() => usePresentationPlayback(conversation, conversationTrack));
  act(() => result.current.next());
  settle();
  act(() => result.current.next());
  tick(5);
  expect(result.current).toMatchObject({ beatIndex: 1, playing: true, animating: true });
  expect(result.current.draft?.text).toBe(message.text);
  const { generation, elapsedMs } = result.current;
  act(() => result.current.next());
  expect(result.current).toMatchObject({ beatIndex: 1, playing: true, generation, elapsedMs });
  expect(result.current.chrome.transcript).toHaveLength(1);
  settle();
  expect(result.current).toMatchObject({ beatIndex: 1, playing: false });
  expect(result.current.chrome.transcript).toHaveLength(2);
});

test("after a beat completes, Next advances exactly one beat and stops at its end", () => {
  const { result } = renderHook(() => usePresentationPlayback(conversation, conversationTrack));
  act(() => result.current.next());
  settle();
  expect(result.current).toMatchObject({ beatIndex: 0, elapsedMs: 600, playing: false, animating: false, ended: false });
  act(() => result.current.next());
  expect(result.current).toMatchObject({ beatIndex: 1, elapsedMs: 0, playing: true });
  settle();
  expect(result.current).toMatchObject({ beatIndex: 1, elapsedMs: 1000, playing: false });
  expect(result.current.chrome.transcript).toHaveLength(2);
  act(() => result.current.next());
  settle();
  expect(result.current).toMatchObject({ beatIndex: 2, elapsedMs: 600, playing: false, ended: true });
  expect(result.current.chrome.transcript).toHaveLength(3);
});

test("paused part-way, Next finishes the current beat without advancing", () => {
  const { result } = renderHook(() => usePresentationPlayback(conversation, conversationTrack));
  act(() => result.current.next());
  settle();
  act(() => result.current.next());
  tick(5);
  act(() => result.current.pause());
  const pausedAt = result.current.elapsedMs;
  expect(result.current).toMatchObject({ beatIndex: 1, playing: false, animating: false, ended: false });
  act(() => result.current.next());
  expect(result.current).toMatchObject({ beatIndex: 1, playing: true, animating: true });
  tick();
  expect(result.current.elapsedMs).toBe(pausedAt + 40);
  settle();
  expect(result.current).toMatchObject({ beatIndex: 1, elapsedMs: 1000, playing: false });
  expect(result.current.chrome.transcript).toHaveLength(2);
  // The last beat finishes the same way.
  act(() => result.current.next());
  tick(2);
  act(() => result.current.pause());
  expect(result.current).toMatchObject({ beatIndex: 2, ended: false });
  act(() => result.current.next());
  settle();
  expect(result.current).toMatchObject({ beatIndex: 2, elapsedMs: 600, playing: false, ended: true });
});

test("the Next button is disabled while a beat animates and enabled once it is done", () => {
  render(<ConversationHost />);
  const next = screen.getByRole("button", { name: "Next" });
  const beat = screen.getByLabelText("Beat");
  expect(next).toBeEnabled();
  fireEvent.click(next);
  expect(next).toBeDisabled();
  settle();
  expect(next).toBeEnabled();
  fireEvent.click(next);
  tick(5);
  expect(next).toBeDisabled();
  fireEvent.keyDown(window, { key: "ArrowRight" });
  expect(beat).toHaveTextContent("1");
  settle();
  expect(beat).toHaveTextContent("1");
  expect(screen.getByLabelText("Messages")).toHaveTextContent("2");
  expect(next).toBeEnabled();
  fireEvent.click(next);
  tick(2);
  // Leaving the tab stops a beat part-way; Next then finishes it.
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  act(() => document.dispatchEvent(new Event("visibilitychange")));
  hidden.mockReturnValue(false);
  expect(next).toBeEnabled();
  fireEvent.click(next);
  expect(next).toBeDisabled();
  settle();
  expect(beat).toHaveTextContent("2");
  expect(next).toBeDisabled();
});

test("validation rejects null send and actions against absent canonical targets", () => {
  const malformed = structuredClone(track);
  (malformed.beats[0]!.cues as unknown[]).unshift({ atMs: 0, kind: "send", messageId: null });
  expect(() => parsePresentation(malformed, script)).toThrow();
  const unavailable = structuredClone(track);
  unavailable.beats[0]!.cues.push({ atMs: 200, kind: "action", action: { kind: "expand", target: "workflow" } });
  expect(() => parsePresentation(unavailable, script)).toThrow();
});

test("short authored timings cannot skip the visible draft and send phases", () => {
  const fast = structuredClone(track);
  fast.beats[1]!.cues.forEach((cue, index) => { cue.atMs = index + 1; });
  const { result } = renderHook(() => usePresentationPlayback(script, fast));
  act(() => result.current.seek(1, 0, true));
  act(() => vi.advanceTimersByTime(40));
  expect(result.current.draft?.text).toBe(message.text);
  expect(result.current.sentMessageId).toBeNull();
  act(() => vi.advanceTimersByTime(40));
  expect(result.current.sentMessageId).toBe(message.messageId);
  expect(result.current.chrome.transcript).toHaveLength(1);
  act(() => vi.advanceTimersByTime(40));
  expect(result.current.chrome.transcript).toHaveLength(2);
  expect(result.current.draft).toBeNull();
});

test("approval eligibility is limited to the immediate completion window", () => {
  const checkpoints = guidedDemoScript.checkpoints;
  const pendingIndex = checkpoints.findIndex(checkpoint => checkpoint.events.some(event => event.payload.type === "gate_pending"));
  const through = checkpoints[pendingIndex]!.events.at(-1)!.sequence;
  const all = checkpoints.slice(0, pendingIndex + 1).flatMap(checkpoint => checkpoint.events);
  const syntheticTrack: PresentationTrack = { schemaVersion: 1, beats: [{ checkpointId: "all", durationMs: 1, cues: [{ atMs: 0, kind: "reveal", throughSequence: through }] }] };
  const pending = presentationFrame({ ...guidedDemoScript, checkpoints: [{ id: "all", title: "All", target: { surface: "transcript" }, events: all }] }, syntheticTrack, 0, 0);
  const eligible = eligiblePresentationApprovals(guidedDemoScript, through, pending.assist);
  expect(eligible).toHaveLength(1);
  const unrelated = { ...guidedDemoScript, checkpoints: [...checkpoints.slice(0, pendingIndex + 1), { id: "gap", title: "Gap", target: { surface: "transcript" as const }, events: [{ ...caller, sequence: through + 1 }] }, ...checkpoints.slice(pendingIndex + 1)] };
  expect(eligiblePresentationApprovals(unrelated, through, pending.assist)).toEqual([]);
});

test("public timing cannot collapse draft, send and commit into one invisible phase", () => {
  const collapsedSend = structuredClone(track);
  collapsedSend.beats[1]!.cues[1]!.atMs = collapsedSend.beats[1]!.cues[0]!.atMs;
  expect(() => parsePresentation(collapsedSend, script)).toThrow();
  const collapsedReveal = structuredClone(track);
  collapsedReveal.beats[1]!.cues[2]!.atMs = collapsedReveal.beats[1]!.cues[1]!.atMs;
  expect(() => parsePresentation(collapsedReveal, script)).toThrow();
});

test("summary workspace opens empty and creation must precede a recorded result", () => {
  const closing: GuidedDemoScript = { ...script, checkpoints: [{ ...script.checkpoints[0]!, events: [
    { ...caller, sequence: 1 },
    { ...caller, eventId: "closing-summary", kind: "summary.update", sequence: 2, payload: { type: "summary", summaryId: "closing", sections: { resolution: "All set." } } },
  ] }] };
  const timing: PresentationTrack = { schemaVersion: 1, beats: [{ checkpointId: "one", durationMs: 2000, cues: [
    { atMs: 0, kind: "action", action: { kind: "tab", target: "summary" } },
    { atMs: 500, kind: "reveal", throughSequence: 1 },
    { atMs: 750, kind: "action", action: { kind: "create-summary" } },
    { atMs: 1500, kind: "reveal", throughSequence: 2 },
  ] }] };
  expect(parsePresentation(timing, closing)).toEqual(timing);
  expect(presentationFrame(closing, timing, 0, 1000).assist.summary).toBeNull();
  expect(presentationFrame(closing, timing, 0, 1600).assist.summary).toEqual({ resolution: "All set." });
  const late = structuredClone(timing);
  late.beats[0]!.cues.splice(2, 1);
  late.beats[0]!.cues.push({ atMs: 1750, kind: "action", action: { kind: "create-summary" } });
  expect(() => parsePresentation(late, closing)).toThrow();
});
