import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HeadlessCompanionClient } from '../src/core/client.js';
import type { CompanionEnvelopeV1 } from '../src/core/types.js';

const conversationId = 'call-races';
const occurredAt = '2026-09-14T00:00:00Z';
function gate(id: string, sequence: number): CompanionEnvelopeV1 {
  return {
    schemaVersion: 'companion_event_v1', conversationId, occurredAt,
    eventId: `event-${sequence}`, sequence, kind: 'gate.pending',
    payload: { type: 'gate_pending', gate: {
      id, gateId: id, executionId: `execution-${id}`, actionDescription: 'Update delivery',
      status: 'PENDING', timestamp: occurredAt,
    } },
  };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const accepted = (operationId: string) => Response.json({ operationId, state: 'waiting' }, { status: 202 });
const clients: HeadlessCompanionClient[] = [];
function client(fetch: typeof globalThis.fetch) {
  const value = new HeadlessCompanionClient({ baseUrl: 'https://demo.example/kit', conversationId, transport: 'sse', fetch });
  clients.push(value);
  return value;
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
});
afterEach(() => {
  clients.splice(0).forEach(value => value.disconnect());
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('approval races', () => {
  it('dispatches one decision and restores only that gate after a failure', async () => {
    const pending = deferred<Response>();
    const fetch = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(new Response(null, { status: 202 }));
    const c = client(fetch);
    c.ingestEnvelope(gate('first', 1));
    c.ingestEnvelope(gate('second', 2));
    const first = c.confirmGate('first', true);
    const failure = expect(first).rejects.toThrow();
    c.ingestEnvelope(gate('first', 3)); // Repeated pending telemetry must not unlock an in-flight request.
    await expect(c.confirmGate('first', false)).rejects.toThrow('already');
    await c.confirmGate('second', true);
    c.ingestEnvelope(gate('third', 4));
    pending.reject(new Error('offline'));
    await failure;
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(c.state.pendingGates.first!.status).toBe('PENDING');
    expect(c.state.pendingGates.second!.status).toBe('CONFIRMED');
    expect(c.state.pendingGates.third!.status).toBe('PENDING');
  });

  it('does not restore a gate removed by a terminal tool event', async () => {
    const pending = deferred<Response>();
    const c = client(vi.fn().mockReturnValue(pending.promise));
    c.ingestEnvelope(gate('first', 1));
    const failure = expect(c.confirmGate('first', true)).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(0);
    c.ingestEnvelope({ ...gate('first', 2), kind: 'tool.execution', payload: {
      type: 'tool_execution', execution: { executionId: 'execution-first', displayName: 'Update delivery', state: 'FAILED' },
    } });
    c.ingestEnvelope(gate('other', 3));
    pending.reject(new Error('response lost'));
    await failure;
    expect(c.state.pendingGates.first).toBeUndefined();
    expect(c.state.pendingGates.other!.status).toBe('PENDING');
  });

  it('does not restore an old gate into reset state when its response fails', async () => {
    const pending = deferred<Response>();
    const c = client(vi.fn().mockReturnValue(pending.promise));
    c.ingestEnvelope(gate('first', 1));
    const failure = expect(c.confirmGate('first', true)).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(0);
    c.reset();
    pending.reject(new Error('old response'));
    await failure;
    expect(c.state.pendingGates).toEqual({});
  });

  it('removes gate on definite failure and surfaces gateway error message without retry control', async () => {
    const errorResponse = Response.json(
      { error: { code: 'GATE_PROVIDER_ERROR', message: 'Companion could not process the confirmation.' } },
      { status: 502, statusText: 'Bad Gateway' }
    );
    const c = client(vi.fn().mockResolvedValue(errorResponse));
    c.ingestEnvelope(gate('first', 1));
    await expect(c.confirmGate('first', true)).rejects.toThrow('Companion could not process the confirmation.');
    expect(c.state.pendingGates.first).toBeUndefined();
  });

  it('keeps pending state during in-flight decision and deletes gate if stream completed first', async () => {
    const pending = deferred<Response>();
    const c = client(vi.fn().mockReturnValue(pending.promise));
    c.ingestEnvelope(gate('first', 1));
    const failure = expect(c.confirmGate('first', true)).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(0);

    // Stream arrives with COMPLETED tool execution while HTTP is still in flight
    c.ingestEnvelope({
      ...gate('first', 2),
      kind: 'tool.execution',
      payload: {
        type: 'tool_execution',
        execution: { executionId: 'execution-first', displayName: 'Update delivery', state: 'COMPLETED' },
      },
    });
    pending.reject(new Error('network dropped'));
    await failure;
    expect(c.state.pendingGates.first).toBeUndefined();
    expect(c.state.toolExecutions[0]!.state).toBe('COMPLETED');
  });
});

describe('reset isolation', () => {
  it('a detached request cannot recreate operations or end the new request spinner', async () => {
    const old = deferred<Response>();
    const current = deferred<Response>();
    const c = client(vi.fn().mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise));
    const canceled = expect(c.ask('Old', { inquiryId: 'inquiry-old' })).rejects.toMatchObject({ operation: 'inquiry' });
    await vi.advanceTimersByTimeAsync(0);
    c.reset();
    const next = c.ask('New', { inquiryId: 'inquiry-new' });
    await vi.advanceTimersByTimeAsync(0);
    old.resolve(accepted('inquiry-old'));
    await canceled;
    expect(c.state.operations['inquiry-old']).toBeUndefined();
    expect(c.state.isGenerating).toBe(true);
    current.resolve(accepted('inquiry-new'));
    await next;
    await vi.advanceTimersByTimeAsync(40_000);
    expect(c.state.operations['inquiry-new']!.state).toBe('failed');
    expect(c.state.isGenerating).toBe(false);
  });

  it('disposes delayed mock answers and summaries on reset', async () => {
    const c = new HeadlessCompanionClient({ baseUrl: 'https://demo.example/kit', conversationId, transport: 'mock' });
    clients.push(c);
    await c.ask('Old question');
    await c.generateSummary();
    c.reset();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(c.state.reactiveThread).toEqual([]);
    expect(c.state.summary).toBeNull();
    expect(c.state.operations).toEqual({});
  });
});
