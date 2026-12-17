// @vitest-environment node
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { recordingSchema } from '../../../middleware/client/src/core/recording-schema.js';
import { assertSupportedSchema, schemaIssue, type JsonSchema } from '../../../middleware/client/src/core/recording-schema-validator.js';

describe('canonical recording schema', () => {
  it('matches the canonical Python DTOs without importing the live calls package', () => {
    const source = `
import importlib.util
import json
from pathlib import Path
import sys
root = Path('middleware/gateway/src').resolve()
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location('_recording_schema_dto', root / 'companion_gateway/calls/recording.py')
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
assert 'companion_gateway.calls' not in sys.modules
print(json.dumps(module.CompanionRecordingV1.model_json_schema(by_alias=True)))
`;
    const actual = execFileSync('uv', ['run', '--project', 'middleware/gateway', '--no-sync', 'python', '-c', source], {
      cwd: fileURLToPath(new URL('../../../', import.meta.url)), encoding: 'utf8',
    });
    expect(recordingSchema).toEqual(JSON.parse(actual));
    expect(() => assertSupportedSchema(recordingSchema)).not.toThrow();
  });

  it('fails on an unsupported schema keyword rather than ignoring a new constraint', () => {
    expect(() => assertSupportedSchema({ type: 'string', not: {} } as JsonSchema)).toThrow(/Unsupported.*keyword/);
    expect(() => assertSupportedSchema({ type: 'string', format: 'email' })).toThrow(/Unsupported.*format/);
  });

  it('checks every constraint family used by the canonical schema', () => {
    const cases: Array<[unknown, JsonSchema]> = [
      [1, { type: 'string' }],
      ['', { type: 'string', minLength: 1 }],
      ['ab', { type: 'string', maxLength: 1 }],
      ['bad', { type: 'string', pattern: '^good$' }],
      [[], { type: 'array', minItems: 1 }],
      [[1, 2], { type: 'array', maxItems: 1 }],
      [[false], { type: 'array', items: { type: 'string' } }],
      [{}, { type: 'object', minProperties: 1 }],
      [{}, { type: 'object', required: ['name'] }],
      [{ name: 3 }, { type: 'object', properties: { name: { type: 'string' } } }],
      [{ unknown: true }, { type: 'object', additionalProperties: false }],
      [{ key: 3 }, { type: 'object', additionalProperties: { type: 'string' } }],
      [Number.NaN, { type: 'number' }],
      [1.5, { type: 'integer' }],
      [2, { type: 'number', maximum: 1 }],
      [-1, { type: 'number', minimum: 0 }],
      [false, { type: 'null' }],
      ['false', { type: 'boolean' }],
      ['invalid', { enum: ['valid'] }],
      ['invalid', { const: 'valid' }],
      [false, { anyOf: [{ type: 'string' }, { type: 'null' }] }],
      [1, { oneOf: [{ type: 'integer' }, { type: 'number' }] }],
    ];
    for (const [value, schema] of cases) expect(schemaIssue(value, schema, 'value')).not.toBeNull();
    expect(schemaIssue('🦊', { type: 'string', maxLength: 1 }, 'value')).toBeNull();
  });

  it.each(['2026-02-30T12:00:00Z', '2025-02-29T12:00:00Z', '2026-01-01', '2026-01-01T25:00:00Z', '2026-01-01T12:00:00+25:00'])(
    'rejects invalid RFC 3339 timestamp %s', value => {
      expect(schemaIssue(value, { type: 'string', format: 'date-time' }, 'value')).not.toBeNull();
    },
  );

  it('accepts leap days and genuine fractional-second UTC export timestamps', () => {
    for (const value of ['2024-02-29T12:00:00Z', '2026-09-07T07:21:18.050287Z', '2026-09-07T07:21:18-05:00']) {
      expect(schemaIssue(value, { type: 'string', format: 'date-time' }, 'value')).toBeNull();
    }
  });
});

it('validates review parameter key names, count, and values without changing the supplied object', () => {
  const schema = {
    type: 'object', maxProperties: 2,
    propertyNames: { type: 'string', pattern: '^[a-z][a-z0-9_]{0,79}$' },
    patternProperties: { '^[a-z]': { type: 'string', maxLength: 5 } },
    additionalProperties: false,
  } as JsonSchema;
  expect(() => assertSupportedSchema(schema)).not.toThrow();
  const valid = { reason: 'short', subject: 'ok' };
  expect(schemaIssue(valid, schema, 'review')).toBeNull();
  expect(valid).toEqual({ reason: 'short', subject: 'ok' });
  for (const invalid of [{ Reason: 'bad' }, { reason: 'too long' }, { one: 'a', two: 'b', three: 'c' }, JSON.parse('{"__proto__":"bad"}')]) {
    expect(schemaIssue(invalid, schema, 'review')).not.toBeNull();
  }
});

it('applies every matching pattern and only applies additionalProperties to unmatched keys', () => {
  const schema = {
    type: 'object', properties: { name: { type: 'string' } },
    patternProperties: { '^n': { maxLength: 4, type: 'string' }, 'e$': { minLength: 2, type: 'string' } },
    additionalProperties: { type: 'boolean' },
  } as JsonSchema;
  expect(schemaIssue({ name: 'Ada', other: true }, schema, 'value')).toBeNull();
  expect(schemaIssue({ name: 'Long name' }, schema, 'value')).not.toBeNull();
  expect(schemaIssue({ name: 'A' }, schema, 'value')).not.toBeNull();
  expect(schemaIssue({ other: 'invalid' }, schema, 'value')).not.toBeNull();
});

it('admits optional/null source kinds on knowledge sources and rejects other values', () => {
  const schema = recordingSchema as JsonSchema;
  const source = schema.$defs!.KnowledgeSourcePayload!;
  for (const sourceKind of [undefined, null, 'web', 'document']) {
    expect(
      schemaIssue(
        { title: 'Delivery policy', ...(sourceKind === undefined ? {} : { sourceKind }) },
        source,
        'source',
        schema,
      ),
    ).toBeNull();
  }
  for (const sourceKind of ['article', 'file', 3]) {
    expect(schemaIssue({ title: 'Delivery policy', sourceKind }, source, 'source', schema)).not.toBeNull();
  }
});

it('admits optional/null citation kinds and receipts while enforcing generated review parameter bounds', () => {
  const schema = recordingSchema as JsonSchema;
  const citation = schema.$defs!.CitationPart;
  for (const sourceKind of [undefined, null, 'web', 'document']) {
    expect(schemaIssue({ type: 'citation', title: 'Delivery policy', ...(sourceKind === undefined ? {} : { sourceKind }) }, citation!, 'citation', schema)).toBeNull();
  }
  const execution = { executionId: 'execution-1', displayName: 'Update delivery note', state: 'COMPLETED', resultReceipt: null };
  expect(schemaIssue(execution, schema.$defs!.ToolExecutionRecordPayload!, 'execution', schema)).toBeNull();
  for (const reviewParameters of [{ BadKey: 'invalid' }, { reason: 'x'.repeat(201) }, Object.fromEntries(Array.from({ length: 11 }, (_, index) => [`key_${index}`, 'ok']))]) {
    expect(schemaIssue({ ...execution, reviewParameters }, schema.$defs!.ToolExecutionRecordPayload!, 'execution', schema)).not.toBeNull();
  }
});
