// @vitest-environment node
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';

import {
  RecordingValidationError,
  validateEnvelopeSequence,
  validateRecording,
  type CompanionRecordingV1,
} from '../../../middleware/client/src/core/recording.js';
import type { CompanionEnvelopeV1 } from '../../../middleware/client/src/core/types.js';

const CONVERSATION_ID = 'conv-recording-test';

function event(sequence: number, overrides: Partial<CompanionEnvelopeV1> = {}): CompanionEnvelopeV1 {
  return {
    schemaVersion: 'companion_event_v1',
    eventId: `evt-${sequence.toString().padStart(4, '0')}`,
    conversationId: CONVERSATION_ID,
    sequence,
    occurredAt: new Date(2026, 0, 1, 0, 0, sequence).toISOString(),
    kind: 'message.upsert',
    payload: { type: 'human_message', messageId: `msg-${sequence}`, authorRole: 'end_user', text: `turn ${sequence}` },
    ...overrides,
  };
}

function recording(overrides: Partial<CompanionRecordingV1> = {}): unknown {
  return {
    schemaVersion: 'companion_recording_v1',
    package: 'cymbal-health',
    golden: 'declined-card',
    recordedAt: '2026-09-06T12:00:00.000Z',
    events: [event(1), event(2), event(3)],
    checkpoints: [
      { id: 'pull-up', title: 'Pull up the member', afterSequence: 1, target: { surface: 'guidance', entityId: 'g-1' } },
      { id: 'wrap-up', title: 'Wrap up', afterSequence: 3, target: { surface: 'summary' } },
    ],
    ...overrides,
  };
}

describe('validateEnvelopeSequence', () => {
  it('accepts a strictly increasing, single-conversation, deduplicated sequence', () => {
    const { conversationId } = validateEnvelopeSequence([event(1), event(2), event(3)]);
    expect(conversationId).toBe(CONVERSATION_ID);
  });

  it('accepts an empty sequence', () => {
    expect(validateEnvelopeSequence([])).toEqual({ conversationId: null });
  });

  it('rejects a non-increasing sequence', () => {
    expect(() => validateEnvelopeSequence([event(1), event(1)])).toThrow(RecordingValidationError);
  });

  it('rejects a duplicated eventId', () => {
    expect(() => validateEnvelopeSequence([event(1), event(2, { eventId: 'evt-0001' })])).toThrow(/duplicated/);
  });

  it('rejects a mixed conversation id', () => {
    expect(() => validateEnvelopeSequence([event(1), event(2, { conversationId: 'conv-other' })])).toThrow(/conversationId/);
  });

  it('rejects an unsupported schemaVersion', () => {
    expect(() => validateEnvelopeSequence([event(1, { schemaVersion: 'companion_event_v0' as never })])).toThrow(/schemaVersion/);
  });
});

describe('validateRecording', () => {
  it.each([
    ['unknown payload', { type: 'invented_payload' }],
    ['missing message body', { type: 'human_message', messageId: 'message', authorRole: 'end_user' }],
    ['unknown nested key', { type: 'human_message', messageId: 'message', authorRole: 'end_user', text: 'Hi', rawProvider: {} }],
    ['non-finite score', { type: 'sentiment', score: Number.NaN, sentiment: 'NEUTRAL' }],
    ['out-of-bounds score', { type: 'sentiment', score: 2, sentiment: 'NEUTRAL' }],
    ['wrong enum', { type: 'sentiment', score: 0, sentiment: 'OKAY' }],
  ])('rejects malformed canonical payload: %s', (_name, payload) => {
    expect(() => validateRecording(recording({ events: [event(1, { payload: payload as never }), event(2), event(3)] }))).toThrow(RecordingValidationError);
  });

  it('rejects malformed kinds and event timestamps', () => {
    for (const change of [{ kind: 'bogus' }, { occurredAt: 'yesterday' }, { occurredAt: '2026-02-30T12:00:00Z' }]) {
      expect(() => validateRecording(recording({ events: [event(1, change), event(2), event(3)] }))).toThrow(RecordingValidationError);
    }
  });

  it('validates the unchanged declined-card export and preserves nullable fields', () => {
    const source = JSON.parse(readFileSync(new URL('../../../demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json', import.meta.url), 'utf8'));
    const original = structuredClone(source);
    const result = validateRecording(source);
    expect(result.events).toEqual(original.events);
    expect(result.events).toHaveLength(19);
    expect(source).toEqual(original);
  });
  it('parses a well-formed recording', () => {
    const parsed = validateRecording(recording());
    expect(parsed.schemaVersion).toBe('companion_recording_v1');
    expect(parsed.package).toBe('cymbal-health');
    expect(parsed.golden).toBe('declined-card');
    expect(parsed.events).toHaveLength(3);
    expect(parsed.checkpoints.map(checkpoint => checkpoint.id)).toEqual(['pull-up', 'wrap-up']);
  });

  it('defaults golden to null when absent', () => {
    const payload = recording();
    delete (payload as Record<string, unknown>).golden;
    const parsed = validateRecording(payload);
    expect(parsed.golden).toBeNull();
  });

  it('accepts null golden explicitly (gateway export skeleton)', () => {
    const parsed = validateRecording(recording({ golden: null }));
    expect(parsed.golden).toBeNull();
  });

  it('accepts empty checkpoints (the gateway export skeleton before authoring)', () => {
    const parsed = validateRecording(recording({ checkpoints: [] }));
    expect(parsed.checkpoints).toEqual([]);
  });

  it('rejects a wrong schemaVersion', () => {
    expect(() => validateRecording(recording({ schemaVersion: 'companion_recording_v0' as never }))).toThrow(
      RecordingValidationError,
    );
  });

  it('rejects a non-object payload', () => {
    expect(() => validateRecording(null)).toThrow(RecordingValidationError);
    expect(() => validateRecording('nope')).toThrow(RecordingValidationError);
  });

  it('rejects an empty package id', () => {
    expect(() => validateRecording(recording({ package: '' }))).toThrow(/package/);
  });

  it('rejects an unparseable recordedAt', () => {
    expect(() => validateRecording(recording({ recordedAt: 'not-a-date' }))).toThrow(/recordedAt/);
  });

  it('propagates envelope sequence violations', () => {
    expect(() => validateRecording(recording({ events: [event(2), event(1)] }))).toThrow(RecordingValidationError);
  });

  it('rejects a checkpoint whose afterSequence is past the last event', () => {
    const payload = recording();
    (payload as { checkpoints: unknown[] }).checkpoints = [
      { id: 'late', title: 'Too late', afterSequence: 99, target: { surface: 'summary' } },
    ];
    expect(() => validateRecording(payload)).toThrow(/past the last recorded event/);
  });

  it('rejects checkpoints out of afterSequence order', () => {
    const payload = recording();
    (payload as { checkpoints: unknown[] }).checkpoints = [
      { id: 'second', title: 'Second', afterSequence: 3, target: { surface: 'summary' } },
      { id: 'first', title: 'First', afterSequence: 1, target: { surface: 'guidance', entityId: 'g-1' } },
    ];
    expect(() => validateRecording(payload)).toThrow(/precede/);
  });

  it('rejects a duplicated checkpoint id', () => {
    const payload = recording();
    (payload as { checkpoints: unknown[] }).checkpoints = [
      { id: 'dup', title: 'One', afterSequence: 1, target: { surface: 'guidance', entityId: 'g-1' } },
      { id: 'dup', title: 'Two', afterSequence: 2, target: { surface: 'summary' } },
    ];
    expect(() => validateRecording(payload)).toThrow(/duplicated/);
  });

  it('rejects a checkpoint target missing surface', () => {
    const payload = recording();
    (payload as { checkpoints: unknown[] }).checkpoints = [
      { id: 'bad', title: 'Bad', afterSequence: 1, target: {} },
    ];
    expect(() => validateRecording(payload)).toThrow(/surface/);
  });

  it('rejects events that are not an array', () => {
    expect(() => validateRecording(recording({ events: {} as never }))).toThrow(/events must be an array/);
  });

  it('rejects checkpoints that are not an array', () => {
    expect(() => validateRecording(recording({ checkpoints: {} as never }))).toThrow(/checkpoints must be an array/);
  });
});


it('accepts an explicit empty smart reply batch without weakening non-empty reply fields', () => {
  const clear = event(1, { kind: 'companion.surface.upsert', payload: { type: 'smart_reply', replies: [] } });
  expect(() => validateEnvelopeSequence([clear])).not.toThrow();
  expect(() => validateEnvelopeSequence([{ ...clear, payload: { type: 'smart_reply', replies: [{ replyId: '', text: '' }] } }])).toThrow();
});
