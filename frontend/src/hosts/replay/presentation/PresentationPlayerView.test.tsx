import { useState } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import { guidedDemoScript } from "../../guided/testFixtures";
import { PresentationPlayerView } from "./PresentationPlayer";
import { usePresentationPlayback } from "./usePresentationPlayback";
import type { PresentationTrack } from "./types";

const events = guidedDemoScript.checkpoints.flatMap(point => point.events);
const caller = events.find(event => event.payload.type === "human_message" && event.payload.authorRole === "end_user")!;
const summary = events.find(event => event.payload.type === "summary")!;
const script: GuidedDemoScript = { packageId: "host-contract", golden: null, checkpoints: [
  { id: "one", title: "Caller", target: { surface: "transcript" }, events: [{ ...caller, sequence: 1 }] },
  { id: "two", title: "Summary", target: { surface: "summary" }, events: [{ ...summary, sequence: 2 }] },
  { id: "three", title: "Future", target: { surface: "transcript" }, events: [{ ...caller, sequence: 3, eventId: "future", payload: { type: "human_message", messageId: "future", text: "Unseen future turn", authorRole: "end_user" } }] },
] };
const track: PresentationTrack = { schemaVersion: 1, beats: script.checkpoints.map((beat, index) => ({ checkpointId: beat.id, durationMs: 300, cues: [{ atMs: 100, kind: "reveal", throughSequence: index + 1 }] })) };
afterEach(() => vi.useRealTimers());

test("host lifecycle and controls share one clock and end only the available prefix", () => {
  vi.useFakeTimers();
  const original = JSON.stringify(script);
  function Host() {
    const playback = usePresentationPlayback(script, track);
    const [ended, setEnded] = useState(false);
    return <><output aria-label="Host prefix">{playback.throughSequence}</output><output aria-label="Journey state">{ended ? "ended" : "active"}</output>
      <button disabled={!playback.assist.summary} onClick={() => { playback.pause(); setEnded(true); }}>End journey</button>
      <button onClick={() => playback.seek(1, 100)}>Inspect recorded summary</button>
      <button onClick={playback.restart}>Restart recording</button>
      <PresentationPlayerView script={script} playback={playback} replayId="11111111-1111-4111-8111-111111111111" displayName="Host test"
        customer={{ fields: [], activity: [] }} customerVisible contextPanel={<p>Actual customer context</p>} />
    </>;
  }
  render(<Host />);
  expect(screen.getByRole("button", { name: "End journey" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  for (let i = 0; i < 10; i++) act(() => vi.advanceTimersByTime(40));
  expect(screen.getByLabelText("Host prefix")).toHaveTextContent("1");
  expect(screen.getByRole("button", { name: "End journey" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Inspect recorded summary" }));
  expect(screen.getByRole("button", { name: "End journey" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "End journey" }));
  act(() => vi.advanceTimersByTime(10_000));
  expect(screen.getByLabelText("Host prefix")).toHaveTextContent("2");
  expect(screen.queryByText("Unseen future turn")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Restart recording" }));
  expect(screen.getByLabelText("Journey state")).toHaveTextContent("ended");
  expect(screen.getByLabelText("Host prefix")).toHaveTextContent("0");
  expect(screen.getByText("Actual customer context")).toBeInTheDocument();
  expect(JSON.stringify(script)).toBe(original);
});

test("a revealed message follows the transcript bottom without disturbing paused inspection", () => {
  vi.useFakeTimers();
  function Host() {
    const playback = usePresentationPlayback(script, track);
    return <PresentationPlayerView script={script} playback={playback} replayId="11111111-1111-4111-8111-111111111111" displayName="Scroll test" customer={{ fields: [], activity: [] }} customerVisible />;
  }
  const { container } = render(<Host />);
  const viewport = container.querySelector<HTMLElement>('.gecx-human-thread [data-slot="aui_thread-viewport"]')!;
  Object.defineProperty(viewport, 'scrollHeight', { configurable: true, get: () => viewport.textContent?.includes(caller.payload.type === 'human_message' ? caller.payload.text : '') ? 900 : 400 });
  act(() => vi.advanceTimersByTime(20));
  expect(viewport.scrollTop).toBe(400);
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  for (let i = 0; i < 10; i++) act(() => vi.advanceTimersByTime(40));
  expect(viewport.scrollTop).toBe(900);
  viewport.scrollTop = 70;
  act(() => vi.advanceTimersByTime(1000));
  expect(viewport.scrollTop).toBe(70);
});

test("header controls keep a single clock, show progress, and preserve transcript state across focus changes", () => {
  vi.useFakeTimers();
  function Host() {
    const [slot, setSlot] = useState<HTMLDivElement | null>(null);
    const playback = usePresentationPlayback(script, track);
    return <><header><div ref={setSlot} data-testid="header-controls" /></header>
      <PresentationPlayerView script={script} playback={playback} controlsContainer={slot} replayId="11111111-1111-4111-8111-111111111111" displayName="Header test" customer={{ fields: [], activity: [] }} customerVisible />
    </>;
  }
  const { container, unmount } = render(<Host />);
  expect(screen.getAllByRole("navigation", { name: "Replay controls" })).toHaveLength(1);
  expect(screen.getByTestId("header-controls")).toContainElement(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByLabelText("Demo step 0 of 3")).toBeVisible();
  const viewport = container.querySelector('.gecx-human-thread [data-slot="aui_thread-viewport"]');
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  for (let i = 0; i < 10; i++) act(() => vi.advanceTimersByTime(40));
  expect(screen.getByLabelText("Demo step 1 of 3")).toBeVisible();
  expect(container.querySelector('[data-demo-current="transcript"]')).toBeVisible();
  expect(container.querySelector('.gecx-human-thread [data-slot="aui_thread-viewport"]')).toBe(viewport);
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByLabelText("Demo step 1 of 3")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  for (let i = 0; i < 10; i++) act(() => vi.advanceTimersByTime(40));
  expect(container.querySelectorAll('[data-demo-current]')).toHaveLength(1);
  expect(container.querySelector('[data-demo-current="summary"]')).toBeVisible();
  fireEvent.click(screen.getByLabelText("Replay options"));
  fireEvent.click(screen.getByRole("button", { name: "Restart" }));
  expect(screen.getByLabelText("Demo step 0 of 3")).toBeVisible();
  expect(container.querySelector('[data-demo-current]')).toBeNull();
  unmount();
  expect(screen.queryByRole("navigation", { name: "Replay controls" })).toBeNull();
});
