import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { CompanionTransportError, HeadlessCompanionClient } from '../src/core/client.js';
import {
  ClientEventSource,
  ClientTransportConfig,
  ClientWebSocket,
  CompanionEnvelope,
} from '../src/core/types.js';

type EventHandler = ((event: Event) => void) | null;

class FakeEventSource implements ClientEventSource {
  onopen: EventHandler = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onerror: EventHandler = null;
  close = vi.fn();
}

class FakeWebSocket implements ClientWebSocket {
  onopen: EventHandler = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onerror: EventHandler = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  close = vi.fn();
}

function operationResponse(operationId = 'operation-action-one', state: 'submitted' | 'waiting' | 'completed' | 'failed' = 'submitted'): Response {
  return new Response(JSON.stringify({ operationId, state }), {
    headers: { 'Content-Type': 'application/json' },
    status: 202,
  });
}

describe('HeadlessCompanionClient', () => {
  let client: HeadlessCompanionClient;

  beforeEach(() => {
    client = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: 'test-conv-001',
      transport: 'mock',
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('should initialize with clean default state', () => {
    const state = client.state;
    expect(state.conversationId).toBe('test-conv-001');
    expect(state.lastCommittedTurnIndex).toBe(-1);
    expect(state.guidances).toHaveLength(0);
    expect(state.workflow).toBeNull();
    expect(state.reactiveThread).toHaveLength(0);
    expect(state.blackboard).toEqual({});
  });

  it('resolves a relative Kit URL against the host origin', async () => {
    const openedUrls: string[] = [];
    const stream = {
      onopen: null,
      onmessage: null,
      onerror: null,
      close: vi.fn(),
    };
    const config = {
      baseUrl: '/api/v1/kit',
      conversationId: 'test-conv-001',
      transport: 'sse',
      origin: 'https://demo.example',
      eventSourceFactory: (url: string) => {
        openedUrls.push(url);
        return stream;
      },
    } as ClientTransportConfig;
    const relativeClient = new HeadlessCompanionClient(config);

    await relativeClient.connect();

    expect(openedUrls).toEqual([
      'https://demo.example/api/v1/kit/stream?conversationId=test-conv-001',
    ]);
  });

  it('maps relative WebSocket URLs to wss while preserving absolute ws bases', async () => {
    const openedUrls: string[] = [];
    const relativeClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'websocket',
      requestContext: () => ({ controllerId: 'agent-tab-one', controllerEpoch: 3 }),
      webSocketFactory: (url) => {
        openedUrls.push(url);
        return new FakeWebSocket();
      },
    });
    const absoluteClient = new HeadlessCompanionClient({
      baseUrl: 'ws://socket.example/api/v1/kit',
      conversationId: 'call-two',
      transport: 'websocket',
      webSocketFactory: (url) => {
        openedUrls.push(url);
        return new FakeWebSocket();
      },
    });

    await relativeClient.connect();
    await absoluteClient.connect();

    expect(openedUrls).toEqual([
      'wss://demo.example/api/v1/kit/ws?conversationId=call-one&controllerId=agent-tab-one&controllerEpoch=3',
      'ws://socket.example/api/v1/kit/ws?conversationId=call-two',
    ]);
  });

  it('reconnects once with fresh controller authority and the latest replay cursor', async () => {
    vi.useFakeTimers();
    const openedUrls: string[] = [];
    const streams: FakeEventSource[] = [];
    let authority = { controllerId: 'agent-tab-one', controllerEpoch: 1 };
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => authority,
      eventSourceFactory: (url) => {
        openedUrls.push(url);
        const stream = new FakeEventSource();
        streams.push(stream);
        return stream;
      },
    });

    await transportClient.connect();
    expect(transportClient.state.isStreaming).toBe(false);
    streams[0]!.onopen?.(new Event('open'));
    expect(transportClient.state.isStreaming).toBe(true);

    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-seven',
      conversationId: 'call-one',
      sequence: 7,
      occurredAt: '2026-08-29T00:00:00Z',
      kind: 'conversation.state',
      payload: { type: 'conversation_state', stage: 'active_text' },
    });
    authority = { controllerId: 'agent-tab-one', controllerEpoch: 2 };

    streams[0]!.onerror?.(new Event('error'));
    streams[0]!.onerror?.(new Event('error'));
    expect(streams[0]!.close).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1_000);

    expect(streams).toHaveLength(2);
    expect(openedUrls).toEqual([
      'https://demo.example/api/v1/kit/stream?conversationId=call-one&controllerId=agent-tab-one&controllerEpoch=1',
      'https://demo.example/api/v1/kit/stream?conversationId=call-one&afterSequence=7&controllerId=agent-tab-one&controllerEpoch=2',
    ]);
  });

  it('coalesces concurrent connect calls into one EventSource owner', async () => {
    const streams: FakeEventSource[] = [];
    let releaseContext: ((value: { controllerId: string; controllerEpoch: number }) => void) | undefined;
    const context = new Promise<{ controllerId: string; controllerEpoch: number }>((resolve) => {
      releaseContext = resolve;
    });
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => context,
      eventSourceFactory: () => {
        const stream = new FakeEventSource();
        streams.push(stream);
        return stream;
      },
    });

    const first = transportClient.connect();
    const second = transportClient.connect();
    releaseContext?.({ controllerId: 'agent-tab-one', controllerEpoch: 1 });
    await Promise.all([first, second]);

    expect(streams).toHaveLength(1);
  });

  it('cancels pending reconnect when explicitly disconnected', async () => {
    vi.useFakeTimers();
    const streams: FakeEventSource[] = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      eventSourceFactory: () => {
        const stream = new FakeEventSource();
        streams.push(stream);
        return stream;
      },
    });

    await transportClient.connect();
    streams[0]!.onerror?.(new Event('error'));
    transportClient.disconnect();
    await vi.advanceTimersByTimeAsync(10_000);

    expect(streams).toHaveLength(1);
  });

  it('bounds reconnect attempts when the stream never opens', async () => {
    vi.useFakeTimers();
    const streams: FakeEventSource[] = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      eventSourceFactory: () => {
        const stream = new FakeEventSource();
        streams.push(stream);
        return stream;
      },
    });

    await transportClient.connect();
    for (const delay of [1_000, 2_000, 4_000, 8_000, 10_000]) {
      streams.at(-1)?.onerror?.(new Event('error'));
      await vi.advanceTimersByTimeAsync(delay);
    }
    streams.at(-1)?.onerror?.(new Event('error'));
    await vi.advanceTimersByTimeAsync(10_000);

    expect(streams).toHaveLength(6);
  });

  it('stops transport ownership when state is reset', async () => {
    vi.useFakeTimers();
    const streams: FakeEventSource[] = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      eventSourceFactory: () => {
        const stream = new FakeEventSource();
        streams.push(stream);
        return stream;
      },
    });

    await transportClient.connect();
    streams[0]!.onerror?.(new Event('error'));
    transportClient.reset();
    await vi.advanceTimersByTimeAsync(10_000);

    expect(streams).toHaveLength(1);
    expect(transportClient.state.isStreaming).toBe(false);
  });

  it('uses fresh mutation authority and caller-owned stable request identities', async () => {
    const requests: Array<{ url: string; init: RequestInit }> = [];
    let authority = { controllerId: 'agent-tab-one', controllerEpoch: 3 };
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      authToken: async () => 'browser-token',
      withCredentials: true,
      requestContext: () => authority,
      fetch: async (input, init = {}) => {
        requests.push({ url: input.toString(), init });
        return operationResponse();
      },
    });
    const ask = transportClient.ask.bind(transportClient) as (
      text: string,
      identity: { inquiryId: string; idempotencyKey: string; operationId: string },
    ) => Promise<void>;

    const identity = {
      inquiryId: 'inquiry-action-one',
      idempotencyKey: 'inquiry-action-one',
      operationId: 'operation-action-one',
    };
    const listener = vi.fn();
    transportClient.subscribe(listener);
    await ask('What is the next step?', identity);
    authority = { controllerId: 'agent-tab-two', controllerEpoch: 4 };
    await ask('What is the next step?', identity);

    expect(requests).toHaveLength(2);
    expect(requests.map(({ url }) => url)).toEqual([
      'https://demo.example/api/v1/kit/inquiry',
      'https://demo.example/api/v1/kit/inquiry',
    ]);
    expect(new Headers(requests[0]!.init.headers).get('X-Pilot-Controller-ID')).toBe('agent-tab-one');
    expect(new Headers(requests[0]!.init.headers).get('X-Pilot-Controller-Epoch')).toBe('3');
    expect(new Headers(requests[0]!.init.headers).get('Authorization')).toBe('Bearer browser-token');
    expect(requests[0]!.init.credentials).toBe('include');
    expect(new Headers(requests[1]!.init.headers).get('X-Pilot-Controller-ID')).toBe('agent-tab-two');
    expect(new Headers(requests[1]!.init.headers).get('X-Pilot-Controller-Epoch')).toBe('4');
    expect(requests.map(({ init }) => JSON.parse(String(init.body)))).toEqual([
      {
        conversation: 'call-one',
        query: 'HUMAN_AGENT_INQUIRY: What is the next step?',
        inquiryId: 'inquiry-action-one',
        idempotencyKey: 'inquiry-action-one',
        lastSequence: 0,
        operationId: 'operation-action-one',
      },
      {
        conversation: 'call-one',
        query: 'HUMAN_AGENT_INQUIRY: What is the next step?',
        inquiryId: 'inquiry-action-one',
        idempotencyKey: 'inquiry-action-one',
        lastSequence: 0,
        operationId: 'operation-action-one',
      },
    ]);
    expect(transportClient.state.reactiveThread.filter(({ id }) => id === identity.inquiryId)).toHaveLength(1);
    // HTTP acceptance now updates operation state too; retries still render
    // exactly one optimistic question in every notification.
    for (const [state] of listener.mock.calls.slice(1)) {
      expect(state.reactiveThread.filter(({ id }: { id: string }) => id === identity.inquiryId)).toHaveLength(1);
    }
  });

  it('allows a host to override mutation controller header names without changing SSE query context', async () => {
    const requests: Array<{ url: string; init: RequestInit }> = [];
    const openedUrls: string[] = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/demo/presenter/kit',
      origin: 'https://demo.example',
      conversationId: 'presenter-call-one',
      transport: 'sse',
      withCredentials: true,
      controllerHeaders: {
        controllerId: 'X-Presenter-Controller-ID',
        controllerEpoch: 'X-Presenter-Controller-Epoch',
      },
      requestContext: () => ({ controllerId: 'presenter-tab-one', controllerEpoch: 7 }),
      eventSourceFactory: (url) => {
        openedUrls.push(url);
        return new FakeEventSource();
      },
      fetch: async (input, init = {}) => {
        requests.push({ url: input.toString(), init });
        return operationResponse('summary-presenter-one');
      },
    });

    await transportClient.connect();
    await transportClient.generateSummary(undefined, { idempotencyKey: 'summary-presenter-one' });

    expect(openedUrls).toEqual([
      'https://demo.example/api/demo/presenter/kit/stream?conversationId=presenter-call-one&controllerId=presenter-tab-one&controllerEpoch=7',
    ]);
    const headers = new Headers(requests[0]!.init.headers);
    expect(headers.get('X-Presenter-Controller-ID')).toBe('presenter-tab-one');
    expect(headers.get('X-Presenter-Controller-Epoch')).toBe('7');
    expect(headers.has('X-Pilot-Controller-ID')).toBe(false);
    expect(headers.has('X-Pilot-Controller-Epoch')).toBe(false);
    expect(requests[0]!.init.credentials).toBe('include');
  });

  it('applies fresh controller headers to every mutation path', async () => {
    const requests: Array<{ url: string; init: RequestInit }> = [];
    let epoch = 10;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => ({ controllerId: 'agent-tab-one', controllerEpoch: epoch++ }),
      fetch: async (input, init = {}) => {
        requests.push({ url: input.toString(), init });
        return new URL(input.toString()).pathname.endsWith('/summary')
          ? operationResponse('summary-action-one')
          : new Response(null, { status: 202 });
      },
    });
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-gate-one',
      conversationId: 'call-one',
      sequence: 9,
      occurredAt: '2026-08-29T00:00:00Z',
      kind: 'gate.pending',
      payload: {
        type: 'gate_pending',
        gate: {
          id: 'gate-one',
          gateId: 'gate-one',
          executionId: 'execution-one',
          actionDescription: 'Approve action',
          status: 'PENDING',
          timestamp: '2026-08-29T00:00:00Z',
        },
      },
    });

    await transportClient.generateSummary(['issue'], { idempotencyKey: 'summary-action-one' });
    await transportClient.submitFeedback('suggestion-one', 'HELPFUL');
    await transportClient.respondToTool('tool-one', { ok: true });
    await transportClient.confirmGate('gate-one', true);

    expect(requests.map(({ url }) => new URL(url).pathname)).toEqual([
      '/api/v1/kit/summary',
      '/api/v1/kit/feedback',
      '/api/v1/kit/tool-response',
      '/api/v1/kit/gate',
    ]);
    expect(requests.map(({ init }) => new Headers(init.headers).get('X-Pilot-Controller-Epoch'))).toEqual([
      '10',
      '11',
      '12',
      '13',
    ]);
    expect(JSON.parse(String(requests[0]!.init.body))).toEqual({
      conversation: 'call-one',
      sections: ['issue'],
      idempotencyKey: 'summary-action-one',
      lastSequence: 9,
    });
    expect(JSON.parse(String(requests[1]!.init.body))).toEqual({
      conversation: 'call-one',
      suggestionId: 'suggestion-one',
      sequence: 9,
      rating: 'HELPFUL',
    });
    expect(JSON.parse(String(requests[3]!.init.body))).toEqual({
      conversation: 'call-one',
      toolCallId: 'gate-one',
      action: 'CONFIRM',
    });
  });

  it('keeps a caller-owned summary identity stable across an explicit retry', async () => {
    const bodies: unknown[] = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async (_input, init = {}) => {
        bodies.push(JSON.parse(String(init.body)));
        return operationResponse('summary-action-one');
      },
    });
    const identity = { idempotencyKey: 'summary-action-one' };

    await transportClient.generateSummary(undefined, identity);
    await transportClient.generateSummary(undefined, identity);

    expect(bodies).toEqual([
      {
        conversation: 'call-one',
        idempotencyKey: 'summary-action-one',
        lastSequence: 0,
      },
      {
        conversation: 'call-one',
        idempotencyKey: 'summary-action-one',
        lastSequence: 0,
      },
    ]);
  });

  it('consumes the typed operation response before completing an inquiry', async () => {
    const response = operationResponse();
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => response,
    });

    await transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    );

    expect(response.bodyUsed).toBe(true);
  });

  it('settles immediately when the HTTP operation is already completed', async () => {
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => operationResponse('inquiry-completed-one', 'completed'),
    });

    await transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' });

    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('turns a failed HTTP operation into a typed terminal failure', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => operationResponse('summary-failed-one', 'failed'),
    });

    await expect(transportClient.generateSummary()).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'summary',
    });
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('terminalizes the matching streamed operation when its inquiry HTTP request fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    let rejectRequest!: (error: Error) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>((_resolve, reject) => { rejectRequest = reject; }),
    });
    const inquiry = transportClient.ask('Question', { inquiryId: 'inquiry-one', operationId: 'operation-one' });
    for (let index = 0; index < 4 && !rejectRequest; index += 1) await Promise.resolve();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-waiting', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-one', state: 'waiting' },
    });
    rejectRequest(new Error('network failed'));

    await expect(inquiry).rejects.toMatchObject({ operation: 'inquiry' });
    expect(transportClient.state.operations['operation-one']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('keeps generating while an overlapping request remains active', async () => {
    const resolvers: Array<(response: Response) => void> = [];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>(resolve => { resolvers.push(resolve); }),
    });
    const first = transportClient.ask('First', { inquiryId: 'inquiry-first' });
    const second = transportClient.ask('Second', { inquiryId: 'inquiry-second' });
    while (resolvers.length < 2) await Promise.resolve();
    resolvers[0]!(operationResponse('operation-first', 'completed'));
    await first;
    expect(transportClient.state.isGenerating).toBe(true);
    resolvers[1]!(operationResponse('operation-second', 'completed'));
    await second;
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('does not reopen an operation when a waiting HTTP ack arrives after its terminal stream event', async () => {
    let resolveRequest!: (response: Response) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>(resolve => { resolveRequest = resolve; }),
    });
    const inquiry = transportClient.ask('Question', { inquiryId: 'inquiry-one', operationId: 'operation-one' });
    while (!resolveRequest) await Promise.resolve();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-completed-first', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-one', state: 'completed' },
    });
    resolveRequest(operationResponse('operation-one', 'waiting'));
    await inquiry;

    expect(transportClient.state.operations['operation-one']!.state).toBe('completed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('keeps an active HTTP request generating when another operation completes on SSE', async () => {
    let resolveRequest!: (response: Response) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>(resolve => { resolveRequest = resolve; }),
    });
    const first = transportClient.ask('Question A', { inquiryId: 'inquiry-a', operationId: 'operation-a' });
    while (!resolveRequest) await Promise.resolve();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-b-complete', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-b', state: 'completed' },
    });
    expect(transportClient.state.isGenerating).toBe(true);
    expect(transportClient.state.operations['operation-a']!.state).toBe('submitted');
    resolveRequest(operationResponse('operation-a', 'completed'));
    await first;
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('persists an accepted waiting operation even before any stream record arrives', async () => {
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => operationResponse('operation-waiting', 'waiting'),
    });
    await transportClient.generateSummary(undefined, { idempotencyKey: 'operation-waiting' });
    expect(transportClient.state.operations['operation-waiting']!.state).toBe('waiting');
    expect(transportClient.state.isGenerating).toBe(true);
  });

  it('settles a streamed waiting summary and notifies subscribers on transport failure', async () => {
    let rejectRequest!: (error: Error) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>((_resolve, reject) => { rejectRequest = reject; }),
    });
    const observed: boolean[] = [];
    transportClient.subscribe(state => observed.push(state.isGenerating));
    const summary = transportClient.generateSummary(undefined, {
      idempotencyKey: 'operation-summary-failure',
    });
    while (!rejectRequest) await Promise.resolve();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-summary-waiting', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-summary-failure', state: 'waiting' },
    });
    rejectRequest(new Error('network failure'));
    await expect(summary).rejects.toMatchObject({ operation: 'summary' });
    expect(transportClient.state.operations['operation-summary-failure']!.state).toBe('failed');
    expect(observed.at(-1)).toBe(false);
  });

  it('bounds a server-assigned summary operation after losing its HTTP response', async () => {
    vi.useFakeTimers();
    let rejectRequest!: (error: Error) => void;
    const fetcher = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => { rejectRequest = reject; }));
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: fetcher,
    });
    const summary = transportClient.generateSummary(undefined, { idempotencyKey: 'summary-client-key' });
    const rejected = expect(summary).rejects.toMatchObject({ operation: 'summary' });
    while (!rejectRequest) await Promise.resolve();
    // KitSummaryRequest does not accept an operationId. The backend creates
    // its own ID, which may reach SSE before the HTTP response is lost.
    expect(JSON.parse(fetcher.mock.calls[0]![1]?.body as string)).toEqual({
      conversation: 'call-one', idempotencyKey: 'summary-client-key', lastSequence: 0,
    });
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'server-summary-waiting', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'summary-server-assigned', state: 'waiting' },
    });
    rejectRequest(new Error('lost HTTP response'));
    await rejected;
    await vi.advanceTimersByTimeAsync(39_999);
    expect(transportClient.state.isGenerating).toBe(true);
    await vi.advanceTimersByTimeAsync(1);
    expect(transportClient.state.operations['summary-server-assigned']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('keeps the first observed deadline through late HTTP acceptance, replay, and unrelated events', async () => {
    vi.useFakeTimers();
    let resolveRequest!: (response: Response) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>(resolve => { resolveRequest = resolve; }),
    });
    const observed: Array<string | undefined> = [];
    transportClient.subscribe(state => observed.push(state.operations['summary-server-assigned']?.state));
    const summary = transportClient.generateSummary(undefined, { idempotencyKey: 'summary-client-key' });
    while (!resolveRequest) await Promise.resolve();
    const waiting: CompanionEnvelope = {
      schemaVersion: 'companion_event_v1', eventId: 'server-summary-first', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'summary-server-assigned', state: 'waiting' },
    };
    transportClient.ingestEnvelope(waiting);
    await vi.advanceTimersByTimeAsync(30_000);
    resolveRequest(operationResponse('summary-server-assigned', 'waiting'));
    await summary;
    transportClient.ingestEnvelope({ ...waiting, eventId: 'server-summary-repeated', sequence: 2 });
    transportClient.ingestEnvelope({
      ...waiting, eventId: 'other-call-completed', conversationId: 'another-call', sequence: 3,
      payload: { type: 'operation_update', operationId: 'summary-server-assigned', state: 'completed' },
    });
    expect(transportClient.state.lastSequence).toBe(2);
    transportClient.ingestEnvelope({
      ...waiting, eventId: 'other-operation-waiting', sequence: 3,
      payload: { type: 'operation_update', operationId: 'other-operation', state: 'waiting' },
    });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(transportClient.state.operations['summary-server-assigned']!.state).toBe('failed');
    expect(transportClient.state.operations['other-operation']!.state).toBe('waiting');
    expect(transportClient.state.isGenerating).toBe(true);
    expect(observed.at(-1)).toBe('failed');
    await vi.advanceTimersByTimeAsync(30_000);
    expect(transportClient.state.operations['other-operation']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('ignores other-call envelopes before host callbacks or state reduction', () => {
    const onEnvelope = vi.fn();
    const onHostEvent = vi.fn();
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      onEnvelope, onHostEvent,
    });
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'foreign-transcript', conversationId: 'another-call', sequence: 50,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'host.transcript',
      payload: { type: 'host_transcript_segment', speaker: 'CALLER', text: 'Another call transcript' },
    });
    expect(onEnvelope).not.toHaveBeenCalled();
    expect(onHostEvent).not.toHaveBeenCalled();
    expect(transportClient.state.lastSequence).toBe(0);
  });

  it('preserves a streamed terminal answer when the original HTTP request fails later', async () => {
    let rejectRequest!: (error: Error) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => new Promise<Response>((_resolve, reject) => { rejectRequest = reject; }),
    });
    const inquiry = transportClient.ask('Question', { inquiryId: 'inquiry-one', operationId: 'operation-one' });
    while (!rejectRequest) await Promise.resolve();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-answer-first', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'companion.surface.upsert',
      payload: {
        type: 'companion_message', messageId: 'answer-one', role: 'companion',
        parts: [{ type: 'text', text: 'Answer' }], operationId: 'operation-one',
      },
    });
    rejectRequest(new Error('late HTTP failure'));

    await expect(inquiry).resolves.toBeUndefined();
    expect(transportClient.state.operations['operation-one']!.state).toBe('completed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('clears only the completed operation timer and cannot overwrite success later', async () => {
    vi.useFakeTimers();
    const responses = [
      operationResponse('operation-one', 'waiting'),
      operationResponse('operation-two', 'waiting'),
    ];
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'sse',
      fetch: async () => responses.shift()!,
    });
    await transportClient.ask('One', { inquiryId: 'inquiry-one', operationId: 'operation-one' });
    await transportClient.ask('Two', { inquiryId: 'inquiry-two', operationId: 'operation-two' });
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-one-complete', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-one', state: 'completed' },
    });
    await vi.advanceTimersByTimeAsync(40_000);
    expect(transportClient.state.operations['operation-one']!.state).toBe('completed');
    expect(transportClient.state.operations['operation-two']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('bounds an accepted operation when no terminal stream event arrives', async () => {
    vi.useFakeTimers();
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => operationResponse('inquiry-waiting-one', 'waiting'),
    });

    await transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' });
    expect(transportClient.state.isGenerating).toBe(true);
    await vi.advanceTimersByTimeAsync(40_000);
    expect(transportClient.state.isGenerating).toBe(false);
    expect(transportClient.state.operations['inquiry-waiting-one']!.state).toBe('failed');
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-replayed-waiting', conversationId: 'call-one', sequence: 2,
      occurredAt: '2026-09-08T00:00:02Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'inquiry-waiting-one', state: 'waiting' },
    });
    expect(transportClient.state.operations['inquiry-waiting-one']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('disconnect settles an accepted operation and ignores a late HTTP response', async () => {
    let resolveResponse!: (response: Response) => void;
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => new Promise<Response>((resolve) => { resolveResponse = resolve; }),
    });
    const inquiry = transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' });
    const terminal = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
    });
    for (let index = 0; index < 4 && !resolveResponse; index += 1) {
      await Promise.resolve();
    }
    expect(resolveResponse).toBeTypeOf('function');
    transportClient.disconnect();
    resolveResponse(operationResponse('inquiry-late-one', 'waiting'));

    await terminal;
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('disconnect cancels an operation whose authority lookup never settles', async () => {
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => new Promise(() => undefined),
      fetch: vi.fn(async () => operationResponse()),
    });
    const inquiry = transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' });
    const terminal = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
    });

    transportClient.disconnect();

    await terminal;
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('does not revive a terminal operation from a stale update after disconnect', async () => {
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit', origin: 'https://demo.example', conversationId: 'call-one', transport: 'mock',
    });
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-before-disconnect', conversationId: 'call-one', sequence: 1,
      occurredAt: '2026-09-08T00:00:00Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-stale', state: 'waiting' },
    });
    transportClient.disconnect();
    transportClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1', eventId: 'evt-after-reconnect', conversationId: 'call-one', sequence: 2,
      occurredAt: '2026-09-08T00:00:02Z', kind: 'operation.update',
      payload: { type: 'operation_update', operationId: 'operation-stale', state: 'waiting' },
    });

    expect(transportClient.state.operations['operation-stale']!.state).toBe('failed');
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('rejects an invalid successful operation response without exposing its body', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const sentinel = 'projects/private/locations/us/conversations/private';
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => new Response(JSON.stringify({ operationId: sentinel }), { status: 202 }),
    });

    let caught: unknown;
    try {
      await transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' });
    } catch (error) {
      caught = error;
    }
    expect(caught).toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: 202,
    });
    expect(String(caught)).not.toContain(sentinel);
  });

  it('rejects an oversized successful operation response with a fixed safe error', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => new Response('x'.repeat(20_000), { status: 202 }),
    });

    await expect(transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    )).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: 202,
    });
  });

  it('bounds a successful operation response body that never settles', async () => {
    vi.useFakeTimers();
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const responseBody = new ReadableStream<Uint8Array>({
      pull: () => new Promise<void>(() => undefined),
    });
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => new Response(responseBody, { status: 202 }),
    });
    const inquiry = transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    );
    const expectation = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: undefined,
    });

    await vi.advanceTimersByTimeAsync(40_000);
    await expectation;
  });

  it('bounds request authority before fetch and never dispatches after a late resolution', async () => {
    vi.useFakeTimers();
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    let resolveContext!: (value: { controllerId: string; controllerEpoch: number }) => void;
    const context = new Promise<{ controllerId: string; controllerEpoch: number }>(resolve => {
      resolveContext = resolve;
    });
    const fetcher = vi.fn(async () => operationResponse());
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => context,
      fetch: fetcher,
    });
    const inquiry = transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    );
    const expectation = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: undefined,
    });

    await vi.advanceTimersByTimeAsync(40_000);
    await expectation;
    resolveContext({ controllerId: 'agent-tab-one', controllerEpoch: 3 });
    await Promise.resolve();
    await Promise.resolve();

    expect(fetcher).not.toHaveBeenCalled();
    expect(JSON.stringify(consoleError.mock.calls)).not.toContain('projects/');
  });

  it('bounds request authority that never resolves without dispatching fetch', async () => {
    vi.useFakeTimers();
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const fetcher = vi.fn(async () => operationResponse());
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => new Promise(() => undefined),
      fetch: fetcher,
    });
    const inquiry = transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    );
    const expectation = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: undefined,
    });

    await vi.advanceTimersByTimeAsync(40_000);
    await expectation;
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('aborts and safely detaches a fetch that ignores the operation deadline', async () => {
    vi.useFakeTimers();
    const sentinel = 'projects/private/locations/us/conversations/private';
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    let rejectFetch!: (reason: unknown) => void;
    let capturedSignal: AbortSignal | undefined;
    const fetcher = vi.fn(async (_input: URL | RequestInfo, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise<Response>((_resolve, reject) => {
        rejectFetch = reject;
      });
    });
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: fetcher,
    });
    const inquiry = transportClient.ask(
      'What is the next step?',
      { inquiryId: 'inquiry-action-one' },
    );
    const expectation = expect(inquiry).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'inquiry',
      status: undefined,
    });

    await vi.advanceTimersByTimeAsync(40_000);
    await expectation;
    expect(capturedSignal?.aborted).toBe(true);
    rejectFetch(new Error(sentinel));
    await Promise.resolve();
    await Promise.resolve();
    expect(JSON.stringify(consoleError.mock.calls)).not.toContain(sentinel);
  });

  it('surfaces typed HTTP failures without discarding the status', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const sentinel = 'projects/private/locations/us/conversations/private';
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => new Response('{}', { status: 409, statusText: sentinel }),
    });

    let caught: unknown;
    try {
      await transportClient.generateSummary(undefined, { idempotencyKey: 'summary-action-one' });
    } catch (error) {
      caught = error;
    }
    expect(caught).toEqual(
      expect.objectContaining<Partial<CompanionTransportError>>({
        name: 'CompanionTransportError',
        operation: 'summary',
        status: 409,
      }),
    );
    expect(String(caught)).not.toContain(sentinel);
    expect(JSON.stringify(consoleError.mock.calls)).not.toContain(sentinel);
    expect(transportClient.state.isGenerating).toBe(false);
  });

  it('wraps network failures as safe typed transport errors', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      fetch: async () => {
        throw new TypeError('socket disclosed an internal endpoint');
      },
    });

    await expect(
      transportClient.ask('What is the next step?', { inquiryId: 'inquiry-action-one' }),
    ).rejects.toEqual(
      expect.objectContaining<Partial<CompanionTransportError>>({
        name: 'CompanionTransportError',
        operation: 'inquiry',
        status: undefined,
        message: 'Inquiry request failed before receiving an HTTP response',
      }),
    );
  });

  it('rejects partial controller context instead of sending weak authority', async () => {
    const transportClient = new HeadlessCompanionClient({
      baseUrl: '/api/v1/kit',
      origin: 'https://demo.example',
      conversationId: 'call-one',
      transport: 'sse',
      requestContext: () => ({ controllerId: 'agent-tab-one' }),
      eventSourceFactory: () => new FakeEventSource(),
    });

    await expect(transportClient.connect()).rejects.toMatchObject({
      name: 'CompanionTransportError',
      operation: 'request-context',
    });
  });

  it('should ingest envelope and update state', () => {
    const envelope: CompanionEnvelope = {
      conversation: 'test-conv-001',
      turnIndex: 0,
      timestamp: '2026-08-27T12:00:00Z',
      generateCompanionSuggestionsResponse: {
        guidances: [
          {
            id: 'g_1',
            title: 'Verify Caller ID',
            suggestedReply: { text: 'Can I have your ID?', confidence: 0.95 },
          },
        ],
      },
    };

    client.ingestEnvelope(envelope);
    expect(client.state.lastCommittedTurnIndex).toBe(0);
    expect(client.state.guidances).toHaveLength(1);
    expect(client.state.guidances[0]!.id).toBe('g_1');
  });

  it('should update and merge blackboard variables', () => {
    client.updateBlackboard({ memberId: 'MEM-12345', planType: 'PPO' });
    expect(client.state.blackboard).toEqual({
      memberId: 'MEM-12345',
      planType: 'PPO',
    });

    client.setContext({ groupNumber: 'GRP-99' });
    expect(client.state.blackboard).toEqual({
      memberId: 'MEM-12345',
      planType: 'PPO',
      groupNumber: 'GRP-99',
    });
  });

  it('should record client-side tool execution responses', async () => {
    await client.respondToTool('tool_call_client_01', { authCode: 'AUTH-992' });

    expect(client.state.toolExecutions).toHaveLength(1);
    expect(client.state.toolExecutions[0]!.executionId).toBe('tool_call_client_01');
    expect(client.state.toolExecutions[0]!.state).toBe('COMPLETED');
    expect(client.state.toolExecutions[0]!.resultPreview).toBeUndefined();
    expect(client.state.executedTools[0]!.resultPreview).toBeUndefined();
  });

  it('should notify subscribers on state change', () => {
    const listener = vi.fn();
    const unsubscribe = client.subscribe(listener);

    expect(listener).toHaveBeenCalledTimes(1); // initial notification

    client.updateBlackboard({ key: 'val' });
    expect(listener).toHaveBeenCalledTimes(2);

    unsubscribe();
    client.updateBlackboard({ key: 'val2' });
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it('should reset client state', () => {
    client.updateBlackboard({ key: 'val' });
    client.reset();
    expect(client.state.blackboard).toEqual({});
    expect(client.state.lastCommittedTurnIndex).toBe(-1);
  });

  it('should dispatch onHostEvent when namespaced host event arrives (G10)', () => {
    const onHostEvent = vi.fn();
    const hostClient = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: 'test-conv-001',
      transport: 'mock',
      onHostEvent,
    });

    const hostEnvelope: CompanionEnvelope = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-host-01',
      conversationId: 'test-conv-001',
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'host.transcript',
      payload: {
        type: 'host_transcript_segment',
        speaker: 'CALLER',
        text: 'Hello, I need help with my policy',
      },
    };

    hostClient.ingestEnvelope(hostEnvelope);
    expect(onHostEvent).toHaveBeenCalledTimes(1);
    expect(onHostEvent).toHaveBeenCalledWith(hostEnvelope);
    expect(hostClient.state.lastSequence).toBe(1);
  });

  it('should generate summary on demand in mock transport (G11)', async () => {
    await client.generateSummary(['issue', 'resolution', 'followUp']);
    // Mock transport triggers summary ingestion via timer
    await new Promise((r) => setTimeout(r, 350));

    expect(client.state.summary).toBeDefined();
    expect(client.state.summary?.issue).toContain('Prior Authorization');
    expect(client.state.summary?.resolution).toContain('AUTH-99120');
  });

  it('should mark suggestion used via submitFeedback (G11)', async () => {
    const submitSpy = vi.spyOn(client, 'submitFeedback');
    await client.markSuggestionUsed('sugg_123', 'I can help with that.');

    expect(submitSpy).toHaveBeenCalledWith('sugg_123', 'CLICKED_AND_COPIED', undefined, 'I can help with that.');
  });
});
