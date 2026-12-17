/**
 * `companion_recording_v1` — the exported click-through recording.
 *
 * `GET /api/v1/calls/{id}/export` returns this shape with empty
 * `checkpoints`; the author adds checkpoints offline (a step's
 * `afterSequence` and the current-target `surface`/`entityId` it should
 * highlight) and commits the file under `demo-build/03-build/companion-replay/recordings/`. The
 * guided host (companion-design-library L6) loads the committed file and
 * replays `events` through the kit's existing mock transport, stepping
 * through `checkpoints` for Back/Advance/Restart.
 */

import type { CompanionEnvelopeV1 } from './types.js';
import { recordingSchema } from './recording-schema.js';
import { assertSupportedSchema, schemaIssue } from './recording-schema-validator.js';

let schemaAdmitted = false;
function admitRecordingSchema(): void {
  if (schemaAdmitted) return;
  assertSupportedSchema(recordingSchema);
  schemaAdmitted = true;
}

/** Mirrors the gateway's `RecordingFocusTarget` — what a checkpoint highlights. */
export interface RecordingFocusTarget {
  surface: string;
  entityId?: string | null | undefined;
}

export interface RecordingCheckpoint {
  id: string;
  title: string;
  /** The cumulative event sequence this checkpoint's target becomes true after. */
  afterSequence: number;
  target: RecordingFocusTarget;
}

export interface CompanionRecordingV1 {
  schemaVersion: 'companion_recording_v1';
  package: string;
  golden: string | null;
  recordedAt: string;
  /** Agent-audience `companion_event_v1` envelopes, in sequence — exactly
   * as the events/replay route would serialize them for this call. */
  events: CompanionEnvelopeV1[];
  checkpoints: RecordingCheckpoint[];
}

export class RecordingValidationError extends Error {}

function fail(message: string): never {
  throw new RecordingValidationError(`Recording: ${message}`);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function requireNonEmptyString(value: unknown, field: string): string {
  if (typeof value !== 'string' || value.length === 0) fail(`${field} must be a nonempty string.`);
  return value;
}

/**
 * Validate one `companion_event_v1` envelope against the wire contract's
 * structural invariants, and against the running history so far: strictly
 * monotonic sequence, no duplicate event ids, one conversation id. This is
 * the same check `useGuidedDemo`'s replay loop applied inline; centralizing
 * it here lets both the recording loader and any other consumer share it.
 */
export function validateEnvelopeSequence(
  events: readonly CompanionEnvelopeV1[],
): { conversationId: string | null } {
  admitRecordingSchema();
  let conversationId: string | null = null;
  let previousSequence = 0;
  const ids = new Set<string>();
  for (const [index, event] of events.entries()) {
    const issue = schemaIssue(event, { $ref: '#/$defs/CompanionEvent' }, `event ${index}`, recordingSchema);
    if (issue) fail(issue);
    if (!isRecord(event)) fail(`event ${index} must be an object.`);
    if (event.schemaVersion !== 'companion_event_v1') fail(`event ${index} has an unsupported schemaVersion.`);
    requireNonEmptyString(event.eventId, `event ${index} eventId`);
    requireNonEmptyString(event.conversationId, `event ${index} conversationId`);
    if (typeof event.sequence !== 'number' || !Number.isInteger(event.sequence) || event.sequence < 1) {
      fail(`event ${index} sequence must be a positive integer.`);
    }
    if (conversationId === null) conversationId = event.conversationId;
    else if (event.conversationId !== conversationId) fail(`event ${index} conversationId does not match the recording's conversation.`);
    if (ids.has(event.eventId)) fail(`event ${index} eventId ${event.eventId} is duplicated.`);
    if (event.sequence <= previousSequence) fail(`event ${index} sequence ${event.sequence} is not strictly increasing.`);
    ids.add(event.eventId);
    previousSequence = event.sequence;
  }
  return { conversationId };
}

function validateTarget(value: unknown, where: string): RecordingFocusTarget {
  if (!isRecord(value)) fail(`${where} target must be an object.`);
  const surface = requireNonEmptyString(value.surface, `${where} target.surface`);
  if (value.entityId !== undefined && value.entityId !== null) requireNonEmptyString(value.entityId, `${where} target.entityId`);
  return { surface, entityId: value.entityId as string | null | undefined };
}

function validateCheckpoint(value: unknown, index: number, maxSequence: number): RecordingCheckpoint {
  const where = `checkpoint ${index}`;
  if (!isRecord(value)) fail(`${where} must be an object.`);
  const id = requireNonEmptyString(value.id, `${where} id`);
  const title = requireNonEmptyString(value.title, `${where} title`);
  if (typeof value.afterSequence !== 'number' || !Number.isInteger(value.afterSequence) || value.afterSequence < 0) {
    fail(`${where} afterSequence must be a nonnegative integer.`);
  }
  if (value.afterSequence > maxSequence) fail(`${where} afterSequence ${value.afterSequence} is past the last recorded event.`);
  const target = validateTarget(value.target, where);
  return { id, title, afterSequence: value.afterSequence, target };
}

/**
 * Parse and validate an untrusted `companion_recording_v1` payload (fetched
 * as a static asset from `/demo-build/03-build/companion-replay/recordings/<golden>.json`).
 * Throws `RecordingValidationError` naming the first violation.
 */
export function validateRecording(value: unknown): CompanionRecordingV1 {
  admitRecordingSchema();
  if (!isRecord(value)) fail('payload must be an object.');
  if (value.schemaVersion !== 'companion_recording_v1') fail('unsupported schemaVersion.');
  const issue = schemaIssue(value, recordingSchema, 'payload');
  if (issue) fail(issue);
  const packageId = requireNonEmptyString(value.package, 'package');
  if (value.golden !== null && value.golden !== undefined) requireNonEmptyString(value.golden, 'golden');
  requireNonEmptyString(value.recordedAt, 'recordedAt');
  if (Number.isNaN(Date.parse(value.recordedAt as string))) fail('recordedAt must be a parseable timestamp.');

  if (!Array.isArray(value.events)) fail('events must be an array.');
  const events = value.events as CompanionEnvelopeV1[];
  validateEnvelopeSequence(events);
  const maxSequence = events.at(-1)?.sequence ?? 0;

  if (!Array.isArray(value.checkpoints)) fail('checkpoints must be an array.');
  const checkpointIds = new Set<string>();
  let previousAfterSequence = -1;
  const checkpoints = value.checkpoints.map((raw, index) => {
    const checkpoint = validateCheckpoint(raw, index, maxSequence);
    if (checkpointIds.has(checkpoint.id)) fail(`checkpoint ${index} id ${checkpoint.id} is duplicated.`);
    if (checkpoint.afterSequence < previousAfterSequence) fail(`checkpoint ${index} afterSequence must not precede the previous checkpoint's.`);
    checkpointIds.add(checkpoint.id);
    previousAfterSequence = checkpoint.afterSequence;
    return checkpoint;
  });

  return {
    schemaVersion: 'companion_recording_v1',
    package: packageId,
    golden: (value.golden as string | null | undefined) ?? null,
    recordedAt: value.recordedAt as string,
    events,
    checkpoints,
  };
}
