import { expect, test } from "vitest";

import type { CompanionEnvelopeV1 } from "@gecx/companion-kit";

import { targetExists } from "../../demo-mode/DemoFocus";
import { foldAssist } from "../../state/companionState";
import { foldChrome } from "../../state/conversationState";
import { guidedDemoScript } from "./testFixtures";

test("the recorded walkthrough has deterministic, ordered Kit events and unique checkpoints", () => {
  const steps = guidedDemoScript.checkpoints;
  const events = steps.flatMap(step => step.events);
  expect(new Set(steps.map(step => step.id)).size).toBe(steps.length);
  expect(new Set(events.map(event => event.eventId)).size).toBe(events.length);
  expect(new Set(events.map(event => event.conversationId)).size).toBe(1);
  expect(events.map(event => event.sequence)).toEqual(events.map((_, index) => index + 1));
  for (const event of events) {
    expect(event.schemaVersion).toBe("companion_event_v1");
    expect(Number.isNaN(Date.parse(event.occurredAt))).toBe(false);
    expect(event).not.toHaveProperty("target");
  }
  // The recording is real Cymbal Health call content by design (it is a
  // companion_recording_v1 export of a live call on the twin) — what must
  // never leak is a raw provider resource name or vendor identifier.
  expect(JSON.stringify(guidedDemoScript)).not.toMatch(/projects\/|dialogflow|vertex ai|google cloud|\bgcp\b|\banthropic\b|\bopenai\b/i);
});

test("checkpoint ids and order match the recording, and every checkpoint's target resolves in its folded state", () => {
  expect(guidedDemoScript.checkpoints.map(step => step.id)).toEqual([
    "opening",
    "identity",
    "confirm-match",
    "sop",
    "sop-card",
    "requirements",
    "gate",
    "reissue",
    "summary",
    "close",
    "wrap-up",
  ]);

  let cumulative: CompanionEnvelopeV1[] = [];
  for (const checkpoint of guidedDemoScript.checkpoints) {
    cumulative = [...cumulative, ...checkpoint.events];
    const assist = foldAssist(cumulative);
    const chrome = foldChrome(cumulative);
    expect(targetExists(checkpoint.target, assist, chrome)).toBe(true);
  }
});
