/**
 * JSON Schema evaluator for the closed keyword set emitted by the canonical
 * Pydantic DTOs. The generated schema owns payload definitions and bounds.
 * Unsupported schema keywords fail explicitly rather than weakening validation.
 */

export interface JsonSchema {
  readonly $ref?: string;
  readonly $defs?: Readonly<Record<string, JsonSchema>>;
  readonly type?: string;
  readonly const?: unknown;
  readonly enum?: readonly unknown[];
  readonly anyOf?: readonly JsonSchema[];
  readonly oneOf?: readonly JsonSchema[];
  readonly properties?: Readonly<Record<string, JsonSchema>>;
  readonly patternProperties?: Readonly<Record<string, JsonSchema>>;
  readonly propertyNames?: JsonSchema;
  readonly additionalProperties?: boolean | JsonSchema;
  readonly required?: readonly string[];
  readonly items?: JsonSchema;
  readonly minItems?: number;
  readonly maxItems?: number;
  readonly minProperties?: number;
  readonly maxProperties?: number;
  readonly minLength?: number;
  readonly maxLength?: number;
  readonly minimum?: number;
  readonly maximum?: number;
  readonly pattern?: string;
  readonly format?: string;
  readonly title?: string;
  readonly description?: string;
  readonly default?: unknown;
  readonly discriminator?: {
    readonly propertyName: string;
    readonly mapping: Readonly<Record<string, string>>;
  };
}

const KEYWORDS = new Set([
  '$ref', '$defs', 'type', 'const', 'enum', 'anyOf', 'oneOf', 'properties',
  'additionalProperties', 'required', 'items', 'minItems', 'maxItems',
  'minProperties', 'maxProperties', 'minLength', 'maxLength', 'minimum', 'maximum', 'pattern',
  'format', 'title', 'description', 'default', 'discriminator', 'patternProperties', 'propertyNames',
]);

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** Must run on generated schema data once, before accepting any payloads. */
export function assertSupportedSchema(schema: JsonSchema): void {
  for (const keyword of Object.keys(schema)) {
    if (!KEYWORDS.has(keyword)) throw new Error(`Unsupported canonical schema keyword: ${keyword}`);
  }
  if (schema.format !== undefined && schema.format !== 'date-time') {
    throw new Error(`Unsupported canonical schema format: ${schema.format}`);
  }
  if (schema.type !== undefined && !['object', 'array', 'string', 'number', 'integer', 'boolean', 'null'].includes(schema.type)) {
    throw new Error(`Unsupported canonical schema type: ${schema.type}`);
  }
  for (const child of Object.values(schema.$defs ?? {})) assertSupportedSchema(child);
  for (const child of Object.values(schema.properties ?? {})) assertSupportedSchema(child);
  for (const child of Object.values(schema.patternProperties ?? {})) assertSupportedSchema(child);
  if (schema.propertyNames) assertSupportedSchema(schema.propertyNames);
  for (const child of [...(schema.anyOf ?? []), ...(schema.oneOf ?? [])]) assertSupportedSchema(child);
  if (schema.items) assertSupportedSchema(schema.items);
  if (object(schema.additionalProperties)) assertSupportedSchema(schema.additionalProperties);
}

function resolve(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (!schema.$ref) return schema;
  const match = /^#\/\$defs\/([^/]+)$/.exec(schema.$ref);
  const key = match?.[1];
  const target = key !== undefined ? root.$defs?.[key] : undefined;
  if (!target) throw new Error(`Unresolved canonical schema reference: ${schema.$ref}`);
  return target;
}

/** RFC 3339 calendar validation; Date.parse alone accepts February 30. */
function timestamp(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|([+-])(\d{2}):(\d{2}))$/.exec(value);
  if (!match) return false;
  const [, year, month, day, hour, minute, second, , offsetHour, offsetMinute] = match;
  const y = Number(year);
  const m = Number(month);
  const leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return m >= 1 && m <= 12 && Number(day) >= 1 && Number(day) <= (days[m - 1] ?? 0)
    && Number(hour) <= 23 && Number(minute) <= 59 && Number(second) <= 59
    && (offsetHour === undefined || Number(offsetHour) <= 23)
    && (offsetMinute === undefined || Number(offsetMinute) <= 59)
    && Number.isFinite(Date.parse(value));
}

/** Returns the first contract violation; never coerces or mutates wire values. */
export function schemaIssue(value: unknown, inputSchema: JsonSchema, path: string, root: JsonSchema = inputSchema): string | null {
  const schema = resolve(inputSchema, root);
  if ('const' in schema && value !== schema.const) return `${path} must equal ${JSON.stringify(schema.const)}.`;
  if (schema.enum && !schema.enum.includes(value)) return `${path} has an unsupported value.`;
  if (schema.discriminator && object(value)) {
    const tag = value[schema.discriminator.propertyName];
    const ref = typeof tag === 'string' && Object.hasOwn(schema.discriminator.mapping, tag)
      ? schema.discriminator.mapping[tag] : undefined;
    if (!ref) return `${path}.${schema.discriminator.propertyName} has an unsupported value.`;
    return schemaIssue(value, { $ref: ref }, path, root);
  }
  if (schema.anyOf) {
    if (!schema.anyOf.some(branch => schemaIssue(value, branch, path, root) === null)) {
      return `${path} must match one of its allowed types.`;
    }
  }
  if (schema.oneOf) {
    if (schema.oneOf.filter(branch => schemaIssue(value, branch, path, root) === null).length !== 1) {
      return `${path} must match exactly one allowed shape.`;
    }
  }
  switch (schema.type) {
    case 'object': {
      if (!object(value)) return `${path} must be an object.`;
      const keys = Object.keys(value);
      if (schema.minProperties !== undefined && keys.length < schema.minProperties) return `${path} has too few entries.`;
      if (schema.maxProperties !== undefined && keys.length > schema.maxProperties) return `${path} has too many entries.`;
      for (const required of schema.required ?? []) {
        if (!Object.hasOwn(value, required)) return `${path}.${required} is required.`;
      }
      for (const [key, child] of Object.entries(value)) {
        if (schema.propertyNames) {
          const issue = schemaIssue(key, schema.propertyNames, `${path} key`, root);
          if (issue) return issue;
        }
        const childSchema = Object.hasOwn(schema.properties ?? {}, key) ? schema.properties?.[key] : undefined;
        const patterns = Object.entries(schema.patternProperties ?? {}).filter(([pattern]) => new RegExp(pattern).test(key));
        for (const constraint of [...(childSchema ? [childSchema] : []), ...patterns.map(([, constraint]) => constraint)]) {
          const issue = schemaIssue(child, constraint, `${path}.${key}`, root);
          if (issue) return issue;
        }
        if (!childSchema && patterns.length === 0) {
          if (schema.additionalProperties === false) return `${path}.${key} is not an allowed field.`;
          if (object(schema.additionalProperties)) {
            const issue = schemaIssue(child, schema.additionalProperties, `${path}.${key}`, root);
            if (issue) return issue;
          }
        }
      }
      break;
    }
    case 'array': {
      if (!Array.isArray(value)) return `${path} must be an array.`;
      if (schema.minItems !== undefined && value.length < schema.minItems) return `${path} has too few items.`;
      if (schema.maxItems !== undefined && value.length > schema.maxItems) return `${path} has too many items.`;
      if (schema.items) {
        for (const [index, child] of value.entries()) {
          const issue = schemaIssue(child, schema.items, `${path}[${index}]`, root);
          if (issue) return issue;
        }
      }
      break;
    }
    case 'string': {
      if (typeof value !== 'string') return `${path} must be a string.`;
      // JSON Schema and Python count Unicode code points, not UTF-16 units.
      const length = Array.from(value).length;
      if (schema.minLength !== undefined && length < schema.minLength) return `${path} is too short.`;
      if (schema.maxLength !== undefined && length > schema.maxLength) return `${path} is too long.`;
      if (schema.pattern && !new RegExp(schema.pattern).test(value)) return `${path} has an invalid format.`;
      if (schema.format === 'date-time' && !timestamp(value)) return `${path} must be an RFC 3339 timestamp.`;
      break;
    }
    case 'number':
    case 'integer': {
      if (typeof value !== 'number' || !Number.isFinite(value)) return `${path} must be a finite number.`;
      if (schema.type === 'integer' && !Number.isSafeInteger(value)) return `${path} must be a safe integer.`;
      if (schema.minimum !== undefined && value < schema.minimum) return `${path} is below its minimum.`;
      if (schema.maximum !== undefined && value > schema.maximum) return `${path} exceeds its maximum.`;
      break;
    }
    case 'boolean':
      if (typeof value !== 'boolean') return `${path} must be a boolean.`;
      break;
    case 'null':
      if (value !== null) return `${path} must be null.`;
      break;
  }
  return null;
}
