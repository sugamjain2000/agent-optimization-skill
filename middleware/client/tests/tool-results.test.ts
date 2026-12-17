import { afterEach, expect, test, vi } from 'vitest';
import { CompanionTransportError, HeadlessCompanionClient } from '../src/core/client.js';

afterEach(() => vi.restoreAllMocks());

test('failed result submission does not report a completed execution', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  const client = new HeadlessCompanionClient({
    conversationId: 'tool-results',
    send: async () => Response.json({ error: { message: 'Rejected' } }, { status: 500 }),
  });
  await expect(client.respondToTool('local-tool', { ok: true })).rejects.toBeInstanceOf(CompanionTransportError);
  expect(client.state.toolExecutions).toEqual([]);
  expect(client.state.executedTools).toEqual([]);
});

test.each(['reset', 'disconnect'] as const)('a late result acknowledgment cannot survive %s', async action => {
  let acknowledge!: (response: Response) => void;
  const sent = vi.fn(() => new Promise<Response>(resolve => { acknowledge = resolve; }));
  const client = new HeadlessCompanionClient({ conversationId: 'tool-results', send: sent });
  const pending = client.respondToTool('local-tool', { ok: true });
  const rejected = expect(pending).rejects.toThrow('canceled');
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  client[action]();
  acknowledge(new Response(null, { status: 204 }));
  await rejected;
  expect(client.state.toolExecutions).toEqual([]);
});

test('a result appears after acknowledgment and retains its tool identity', async () => {
  let acknowledge!: (response: Response) => void;
  const sent = vi.fn(() => new Promise<Response>(resolve => { acknowledge = resolve; }));
  const client = new HeadlessCompanionClient({ conversationId: 'tool-results', send: sent });
  const pending = client.respondToTool('local-tool', { ok: true });
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  expect(client.state.toolExecutions).toEqual([]);
  acknowledge(new Response(null, { status: 204 }));
  await pending;
  expect(client.state.toolExecutions).toEqual([expect.objectContaining({ executionId: 'local-tool', state: 'COMPLETED' })]);
});

test('a late acknowledgment preserves a provider result received while submitting', async () => {
  let acknowledge!: (response: Response) => void;
  const sent = vi.fn(() => new Promise<Response>(resolve => { acknowledge = resolve; }));
  const client = new HeadlessCompanionClient({ conversationId: 'tool-results', send: sent });
  const pending = client.respondToTool('local-tool', { ok: true });
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  client.ingestEnvelope({
    schemaVersion: 'companion_event_v1', eventId: 'provider-result', sequence: 1,
    conversationId: 'tool-results', occurredAt: '2026-10-19T12:00:00Z', kind: 'tool.execution',
    payload: { type: 'tool_execution', execution: {
      executionId: 'local-tool', displayName: 'Provider tool', tool: '', action: '', state: 'FAILED', error: 'Rejected by provider', truncated: false,
    } },
  });
  acknowledge(new Response(null, { status: 204 }));
  await pending;
  expect(client.state.toolExecutions).toEqual([expect.objectContaining({ executionId: 'local-tool', displayName: 'Provider tool', state: 'FAILED' })]);
});

test('acknowledgment settles an existing execution in one row and preserves its identity', async () => {
  const client = new HeadlessCompanionClient({
    conversationId: 'tool-results', send: async () => new Response(null, { status: 204 }),
  });
  client.ingestEnvelope({
    schemaVersion: 'companion_event_v1', eventId: 'provider-start', sequence: 1,
    conversationId: 'tool-results', occurredAt: '2026-10-19T12:00:00Z', kind: 'tool.execution',
    payload: { type: 'tool_execution', execution: {
      executionId: 'local-tool', displayName: 'Check eligibility', tool: 'eligibility', action: 'check', state: 'TRIGGERED',
    } },
  });
  await client.respondToTool('local-tool', { ok: true });
  expect(client.state.toolExecutions).toEqual([expect.objectContaining({
    executionId: 'local-tool', displayName: 'Check eligibility', tool: 'eligibility', action: 'check', state: 'COMPLETED',
  })]);
  expect(client.state.executedTools).toEqual(client.state.toolExecutions);
});
