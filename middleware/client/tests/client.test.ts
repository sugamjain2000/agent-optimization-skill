import { describe, it, expect, vi, beforeEach } from 'vitest';
import { HeadlessCompanionClient } from '../src/core/client.js';
import { CompanionEnvelope } from '../src/core/types.js';

describe('HeadlessCompanionClient', () => {
  let client: HeadlessCompanionClient;

  beforeEach(() => {
    client = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: 'test-conv-001',
      transport: 'mock',
    });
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
    expect(client.state.guidances[0].id).toBe('g_1');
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
    expect(client.state.toolExecutions[0].executionId).toBe('tool_call_client_01');
    expect(client.state.toolExecutions[0].state).toBe('COMPLETED');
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

  it('resolves a relative baseUrl and carries config.query on every request', async () => {
    // A relative baseUrl (e.g. "/api/v1/kit") must resolve to an absolute
    // URL — `new URL("/api/v1/kit/feedback")` alone throws — and config.query
    // must ride the request, since EventSource cannot set headers and some
    // routes require identity (e.g. the pilot's tab controller id/epoch).
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    vi.stubGlobal('fetch', fetchMock);
    try {
      const relClient = new HeadlessCompanionClient({
        baseUrl: '/api/v1/kit',
        origin: 'http://localhost',
        conversationId: 'conv-rel-1',
        query: { controllerId: 'tab-abc', controllerEpoch: 3 },
      });
      await relClient.submitFeedback('sugg_1', 'HELPFUL');

      expect(fetchMock).toHaveBeenCalledTimes(1);
      const url = new URL(String(fetchMock.mock.calls[0][0]));
      expect(url.pathname).toBe('/api/v1/kit/feedback');
      expect(url.searchParams.get('controllerId')).toBe('tab-abc');
      expect(url.searchParams.get('controllerEpoch')).toBe('3');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('does not restore a gate after an authoritative failed tool event while its request rejects', async () => {
    let rejectFetch!: (error: Error) => void;
    const fetchMock = vi.fn(() => new Promise<Response>((_, reject) => { rejectFetch = reject; }));
    const client = new HeadlessCompanionClient({ baseUrl: 'http://localhost/api/v1/kit', conversationId: 'conv-gate', fetch: fetchMock });
    client.ingestEnvelope({ schemaVersion: 'companion_event_v1', eventId: 'gate-1', conversationId: 'conv-gate', sequence: 1, occurredAt: '2026-09-08T00:00:00Z', kind: 'gate.pending', payload: { type: 'gate_pending', gate: { id: 'gate-1', gateId: 'gate-1', executionId: 'exec-1', actionDescription: 'Action', status: 'PENDING', timestamp: '2026-09-08T00:00:00Z' } } });
    const pending = client.confirmGate('gate-1', true);
    const rejected = expect(pending).rejects.toThrow();
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    client.ingestEnvelope({ schemaVersion: 'companion_event_v1', eventId: 'tool-failed', conversationId: 'conv-gate', sequence: 2, occurredAt: '2026-09-08T00:00:01Z', kind: 'tool.execution', payload: { type: 'tool_execution', execution: { executionId: 'exec-1', displayName: 'Action', state: 'FAILED' } } });
    expect(client.state.pendingGates['gate-1']).toBeUndefined();
    client.ingestEnvelope({ schemaVersion: 'companion_event_v1', eventId: 'gate-2', conversationId: 'conv-gate', sequence: 3, occurredAt: '2026-09-08T00:00:02Z', kind: 'gate.pending', payload: { type: 'gate_pending', gate: { id: 'gate-2', gateId: 'gate-2', executionId: 'exec-2', actionDescription: 'Other', status: 'PENDING', timestamp: '2026-09-08T00:00:02Z' } } });
    rejectFetch(new Error('network'));
    await rejected;
    expect(client.state.pendingGates['gate-1']).toBeUndefined();
    expect(client.state.pendingGates['gate-2']).toBeDefined();
  });
});

it('does not dispatch a duplicate decision while the first is awaiting a response', async () => {
  let resolve!: (response: Response) => void;
  const fetch = vi.fn(() => new Promise<Response>(done => { resolve = done; }));
  const c = new HeadlessCompanionClient({baseUrl:'http://localhost/api/v1/kit', conversationId:'duplicate-gate', fetch});
  c.ingestEnvelope({schemaVersion:'companion_event_v1', eventId:'g', conversationId:'duplicate-gate', sequence:1, occurredAt:'2026-09-12T00:00:00Z', kind:'gate.pending', payload:{type:'gate_pending',gate:{id:'g',gateId:'g',executionId:'e',actionDescription:'Create case',status:'PENDING',timestamp:'2026-09-12T00:00:00Z'}}});
  const first=c.confirmGate('g',true);
  await vi.waitFor(()=>expect(fetch).toHaveBeenCalledTimes(1));
  await expect(c.confirmGate('g',true)).rejects.toThrow('already');
  expect(fetch).toHaveBeenCalledTimes(1);
  resolve(new Response('{}',{status:200}));await first;
});

describe('HeadlessCompanionClient - Workflow Actions', () => {
  it('posts workflow override actions to /workflow in HTTP mode', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('{"status":"ok"}', { status: 200, headers: { 'Content-Type': 'application/json' } })
    );
    const httpClient = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000/api/v1/kit',
      conversationId: 'conv-wf-http',
      fetch: fetchMock,
    });

    await httpClient.startWorkflow('wf_card_decline');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe('http://localhost:8000/api/v1/kit/workflow');
    expect(JSON.parse(String(init?.body))).toEqual({
      conversation: 'conv-wf-http',
      action: 'start_workflow',
      workflowId: 'wf_card_decline',
    });

    await httpClient.editStepVariables('wf_card_decline', 'step_1', { claim_id: 'CLM-99' });
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
      conversation: 'conv-wf-http',
      action: 'edit_variables',
      workflowId: 'wf_card_decline',
      stepId: 'step_1',
      variables: { claim_id: 'CLM-99' },
    });
  });

  it('applies local workflow transitions in mock transport mode', async () => {
    const mockClient = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: 'conv-wf-mock',
      transport: 'mock',
    });

    mockClient.ingestEnvelope({
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-wf-init',
      conversationId: 'conv-wf-mock',
      sequence: 1,
      occurredAt: '2026-09-12T00:00:00Z',
      kind: 'workflow.update',
      payload: {
        type: 'workflow_state',
        workflow: {
          workflowId: 'wf_1',
          workflowDisplayName: 'Test Workflow',
          executionState: 'RUNNING',
          activeStepId: 's1',
          steps: [
            { stepId: 's1', stepTitle: 'Step 1', state: 'ACTIVE', collectedVariables: {} },
            { stepId: 's2', stepTitle: 'Step 2', state: 'NOT_STARTED', collectedVariables: {} },
          ],
        },
      },
    });

    await mockClient.editStepVariables('wf_1', 's1', { member_id: 'M-100' });
    expect(mockClient.state.workflow?.steps[0]?.collectedVariables).toEqual({ member_id: 'M-100' });

    await mockClient.completeStep('wf_1', 's1');
    expect(mockClient.state.workflow?.steps[0]?.state).toBe('DONE');
    expect(mockClient.state.workflow?.activeStepId).toBe('s2');
    expect(mockClient.state.workflow?.steps[1]?.state).toBe('ACTIVE');

    await mockClient.revertStep('wf_1', 's1');
    expect(mockClient.state.workflow?.activeStepId).toBe('s1');
    expect(mockClient.state.workflow?.steps[0]?.state).toBe('ACTIVE');
    expect(mockClient.state.workflow?.steps[1]?.state).toBe('NOT_STARTED');

    await mockClient.exitWorkflow('wf_1');
    expect(mockClient.state.workflow?.executionState).toBe('MANUALLY_EXITED');
  });
});
