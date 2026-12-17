import type { CompanionEnvelopeV1, CompanionRecordingV1 } from "@gecx/companion-kit";
import { expect, test } from "vitest";

import { compileRecording } from "./recordingScript";

const CONVERSATION_ID = "conv-recording-script-test";

function event(sequence: number, overrides: Partial<CompanionEnvelopeV1> = {}): CompanionEnvelopeV1 {
  return {
    schemaVersion: "companion_event_v1",
    eventId: `evt-${sequence}`,
    conversationId: CONVERSATION_ID,
    sequence,
    occurredAt: new Date(2026, 0, 1, 0, 0, sequence).toISOString(),
    kind: "message.upsert",
    payload: { type: "human_message", messageId: `msg-${sequence}`, authorRole: "end_user", text: `turn ${sequence}` },
    ...overrides,
  };
}

function recording(overrides: Partial<CompanionRecordingV1> = {}): CompanionRecordingV1 {
  return {
    schemaVersion: "companion_recording_v1",
    package: "cymbal-health",
    golden: "declined-card",
    recordedAt: "2026-09-06T00:00:00.000Z",
    events: [event(1), event(2), event(3)],
    checkpoints: [
      { id: "start", title: "Start", afterSequence: 1, target: { surface: "transcript" } },
      { id: "middle", title: "Middle", afterSequence: 2, target: { surface: "transcript" } },
      { id: "end", title: "End", afterSequence: 3, target: { surface: "transcript" } },
    ],
    ...overrides,
  };
}

test("slices the flat event list into one cumulative window per checkpoint", () => {
  const script = compileRecording(recording());
  expect(script.packageId).toBe("cymbal-health");
  expect(script.golden).toBe("declined-card");
  expect(script.checkpoints.map(checkpoint => checkpoint.id)).toEqual(["start", "middle", "end"]);
  expect(script.checkpoints.map(checkpoint => checkpoint.events.length)).toEqual([1, 1, 1]);
  expect(script.checkpoints.flatMap(checkpoint => checkpoint.events).map(item => item.sequence)).toEqual([1, 2, 3]);
});

test("is deterministic for the same recording", () => {
  const first = compileRecording(recording());
  const second = compileRecording(recording());
  expect(first).toEqual(second);
});

test("carries golden through as null (the gateway export skeleton)", () => {
  const script = compileRecording(recording({ golden: null }));
  expect(script.golden).toBeNull();
});

test("rejects a recording with no checkpoints", () => {
  expect(() => compileRecording(recording({ checkpoints: [] }))).toThrow(/no checkpoints/);
});

test("rejects a checkpoint that carries no new events", () => {
  expect(() =>
    compileRecording(
      recording({
        checkpoints: [
          { id: "start", title: "Start", afterSequence: 1, target: { surface: "transcript" } },
          { id: "stuck", title: "Stuck", afterSequence: 1, target: { surface: "transcript" } },
        ],
      }),
    ),
  ).toThrow(/no new events/);
});

test("rejects a checkpoint whose target never resolves", () => {
  expect(() =>
    compileRecording(
      recording({
        checkpoints: [{ id: "start", title: "Start", afterSequence: 1, target: { surface: "summary" } }],
      }),
    ),
  ).toThrow(/unresolved target/);
});

test("rejects an unsupported target surface", () => {
  expect(() =>
    compileRecording(
      recording({
        checkpoints: [{ id: "start", title: "Start", afterSequence: 1, target: { surface: "made-up" as never } }],
      }),
    ),
  ).toThrow(/unsupported target surface/);
});
