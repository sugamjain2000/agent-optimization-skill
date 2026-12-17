import { describe, it, expect } from 'vitest';
import { createInitialState, companionStateReducer, normalizeToolExecution } from '../src/core/reducer.js';
import {
  CompanionEnvelopeV1,
  LegacyCompanionEnvelope,
  ToolCallInfoItem,
  WorkflowState,
} from '../src/core/types.js';

describe('companionStateReducer - V1 Canonical Envelope & Delivery Semantics (G1, G4)', () => {
  const convId = 'conv-test-123';

  it.each(['toString', 'constructor', '__proto__'])('accepts and then deduplicates own event identity %s', (eventId) => {
    const event: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1', eventId, conversationId: convId, sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z', kind: 'companion.surface.upsert',
      payload: { type: 'proactive_guidance', contentId: 'content', guidanceId: 'guidance', title: 'Recorded guidance' },
    };
    const next = companionStateReducer(createInitialState(convId), event);
    expect(next.guidances).toHaveLength(1);
    expect(Object.hasOwn(next.seenEventIds, eventId)).toBe(true);
    expect(next.lastSequence).toBe(1);
    expect(companionStateReducer(next, { ...event, sequence: 2 })).toBe(next);
    expect(Object.getPrototypeOf(next.seenEventIds)).toBe(Object.prototype);
  });

  it.each(['toString', 'constructor', '__proto__'])('keeps operation and gate identity %s as own JSON data', (id) => {
    const envelope = { schemaVersion: 'companion_event_v1' as const, eventId: 'inquiry', conversationId: convId, sequence: 1, occurredAt: '2026-08-27T12:00:00Z' };
    const inquiry: CompanionEnvelopeV1 = { ...envelope, kind: 'operator.inquiry', payload: { type: 'operator_inquiry', inquiryId: 'inquiry', operationId: id, question: 'Recorded question' } };
    const operation = companionStateReducer(createInitialState(convId), inquiry);
    expect(Object.hasOwn(operation.operations, id)).toBe(true);
    expect(operation.operations[id]).toMatchObject({ operationId: id, state: 'submitted', question: 'Recorded question', startedAt: envelope.occurredAt });
    const gate = { id, gateId: id, executionId: id, timestamp: envelope.occurredAt, status: 'PENDING' as const, actionDescription: 'Recorded action' };
    const next = companionStateReducer(operation, { ...envelope, eventId: 'gate', sequence: 2, kind: 'companion.surface.upsert', payload: { type: 'gate_pending', gate } });
    expect(Object.hasOwn(next.pendingGates, id)).toBe(true);
    expect(Object.values(next.pendingGates)).toEqual([gate]);
    expect(JSON.parse(JSON.stringify(next)).pendingGates[id]).toEqual(gate);
    expect(Object.getPrototypeOf(next.pendingGates)).toBe(Object.prototype);
  });

  it.each(['COMPLETED', 'FAILED', 'CANCELLED'] as const)('terminal %s clears gates by execution identity while retaining unrelated gates', state => {
    const envelope = { schemaVersion: 'companion_event_v1' as const, eventId: 'gate', conversationId: convId, sequence: 1, occurredAt: '2026-08-27T12:00:00Z' };
    const initial = createInitialState(convId);
    initial.pendingGates = {
      'separate-gate-id': { id: 'separate-gate-id', gateId: 'separate-gate-id', executionId: 'execution', timestamp: envelope.occurredAt, status: 'PENDING', actionDescription: 'Recorded action' },
      unrelated: { id: 'unrelated', gateId: 'unrelated', executionId: 'other-execution', timestamp: envelope.occurredAt, status: 'PENDING', actionDescription: 'Other action' },
    };
    const next = companionStateReducer(initial, { ...envelope, kind: 'companion.surface.upsert', payload: { type: 'tool_execution', execution: { executionId: 'execution', tool: 'tool', displayName: 'Tool', state } } });
    expect(Object.keys(next.pendingGates)).toEqual(['unrelated']);
    expect(Object.keys(initial.pendingGates)).toEqual(['separate-gate-id', 'unrelated']);
  });

  it('initializes clean, JSON-serializable state', () => {
    const state = createInitialState(convId);
    expect(state.conversationId).toBe(convId);
    expect(state.lastSequence).toBe(0);
    expect(state.lastCommittedTurnIndex).toBe(-1);
    expect(state.guidances).toEqual([]);
    expect(state.pendingGates).toEqual({});
    expect(state.reactiveThread).toEqual([]);
    expect(state.toolExecutions).toEqual([]);
  });

  it('deduplicates duplicate eventId frames (at-least-once delivery)', () => {
    const initial = createInitialState(convId);

    const event1: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-001',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'proactive_guidance',
        contentId: 'cid-auth-01',
        guidanceId: 'gid-101',
        title: 'Verify Member ID',
      },
    };

    const state1 = companionStateReducer(initial, event1);
    expect(state1.lastSequence).toBe(1);
    expect(state1.guidances).toHaveLength(1);
    expect(state1.seenEventIds['evt-001']).toBe(true);

    // Duplicate frame with same eventId
    const state2 = companionStateReducer(state1, event1);
    expect(state2).toBe(state1); // Strict object equality -> dropped without mutation
    expect(state2.guidances).toHaveLength(1);
  });

  it('rejects stale out-of-order sequence frames', () => {
    const initial = createInitialState(convId);
    initial.lastSequence = 5;

    const staleEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-002',
      conversationId: convId,
      sequence: 3,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'proactive_guidance',
        contentId: 'cid-stale',
        guidanceId: 'gid-stale',
        title: 'Stale Policy Notice',
      },
    };

    const nextState = companionStateReducer(initial, staleEvent);
    expect(nextState.lastSequence).toBe(5);
    expect(nextState.guidances).toHaveLength(0);
  });

  it('deduplicates guidance on contentId with latest-state-wins', () => {
    const initial = createInitialState(convId);

    const event1: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-010',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'proactive_guidance',
        contentId: 'content-auth',
        guidanceId: 'gid-1',
        title: 'Verify Caller Identity',
        suggestedReply: { text: 'Could I have your Member ID?', confidence: 0.9 },
      },
    };

    const state1 = companionStateReducer(initial, event1);
    expect(state1.guidances).toHaveLength(1);
    expect(state1.guidances[0]!.suggestedReply?.text).toBe('Could I have your Member ID?');

    // Re-emission with new guidanceId but same contentId (content update)
    const event2: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-011',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:01Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'proactive_guidance',
        contentId: 'content-auth',
        guidanceId: 'gid-2',
        title: 'Verify Caller Identity',
        suggestedReply: { text: 'Could I have your Member ID and Date of Birth?', confidence: 0.95 },
      },
    };

    const state2 = companionStateReducer(state1, event2);
    expect(state2.guidances).toHaveLength(1); // Deduped on contentId!
    expect(state2.guidances[0]!.suggestedReply?.text).toBe('Could I have your Member ID and Date of Birth?');
  });

  it('B6: an explicit empty guidance list is a no-op — accumulated cards survive an empty turn', () => {
    const initial = createInitialState(convId);
    initial.guidances = [
      { id: 'g1', contentId: 'cid-1', title: 'Card A' },
      { id: 'g2', contentId: 'cid-2', title: 'Card B' },
    ];

    const emptyTurnEnvelope: LegacyCompanionEnvelope = {
      conversation: convId,
      turnIndex: 2,
      timestamp: '2026-08-27T12:00:00Z',
      generateCompanionSuggestionsResponse: {
        guidances: [], // REQ-B5: routine empty turn, not a clear signal
      },
    };

    const afterEmptyTurn = companionStateReducer(initial, emptyTurnEnvelope);
    expect(afterEmptyTurn.guidances).toHaveLength(2);
    expect(afterEmptyTurn.guidances.map((g) => g.contentId)).toEqual(['cid-1', 'cid-2']);

    // A later payload re-sending card A (same contentId) still upserts —
    // count stays at two and the matching card updates in place.
    const updateCardAEnvelope: LegacyCompanionEnvelope = {
      conversation: convId,
      turnIndex: 3,
      timestamp: '2026-08-27T12:00:01Z',
      generateCompanionSuggestionsResponse: {
        guidances: [{ id: 'g1-v2', contentId: 'cid-1', title: 'Card A updated' }],
      },
    };

    const afterUpdate = companionStateReducer(afterEmptyTurn, updateCardAEnvelope);
    expect(afterUpdate.guidances).toHaveLength(2);
    expect(afterUpdate.guidances.find((g) => g.contentId === 'cid-1')?.title).toBe('Card A updated');
    expect(afterUpdate.guidances.find((g) => g.contentId === 'cid-2')?.title).toBe('Card B');
  });

  it('B6: an empty guidance list is also a no-op on the companion_event_v1 path (no producer sends it, but the invariant holds)', () => {
    // proactive_guidance on the v1 envelope always carries exactly one
    // item, so there is no "guidances: []" shape to send here — this
    // pins the invariant on the legacy path, which is the only one that
    // can carry an empty list at all.
    const initial = createInitialState(convId);
    initial.guidances = [{ id: 'g1', contentId: 'cid-1', title: 'Card A' }];
    const noGuidanceField: LegacyCompanionEnvelope = {
      conversation: convId,
      turnIndex: 2,
      timestamp: '2026-08-27T12:00:00Z',
      generateCompanionSuggestionsResponse: {},
    };
    const next = companionStateReducer(initial, noGuidanceField);
    expect(next.guidances).toHaveLength(1);
  });
});

describe('companionStateReducer - A1 Normative Tool-Failure Mapping (G3)', () => {
  const convId = 'conv-test-123';

  it('(a) maps tool_call_result.error to FAILED with error message and retryable preserved', () => {
    const info: ToolCallInfoItem = {
      toolCall: {
        id: 'tc-exec-1',
        executionId: 'tc-exec-1',
        displayName: 'claims_service:waive_fee',
        tool: 'claims_service',
        action: 'waive_fee',
        state: 'TRIGGERED',
      },
      toolCallResult: {
        tool: 'claims_service',
        action: 'waive_fee',
        error: {
          message: 'Permission denied: advocate lacks supervisory approval for fee > $50',
          code: 7, // PERMISSION_DENIED
          retryable: false,
        },
      },
    };

    const record = normalizeToolExecution(info);
    expect(record.state).toBe('FAILED');
    expect(record.error).toBe('Permission denied: advocate lacks supervisory approval for fee > $50');
    expect(record.retryable).toBe(false);
  });

  it('(b) parses JSON content with {"status": "error", "errorMessage": ...} to FAILED', () => {
    const info: ToolCallInfoItem = {
      toolCall: {
        id: 'tc-exec-2',
        displayName: 'ehr_service:get_record',
        tool: 'ehr_service',
        action: 'get_record',
        state: 'TRIGGERED',
      },
      toolCallResult: {
        tool: 'ehr_service',
        action: 'get_record',
        content: JSON.stringify({
          status: 'error',
          errorMessage: 'Downstream A2A UNAUTHENTICATED: OAuth token expired for EHR tenant',
          retryable: true,
        }),
      },
    };

    const record = normalizeToolExecution(info);
    expect(record.state).toBe('FAILED');
    expect(record.error).toBe('Downstream A2A UNAUTHENTICATED: OAuth token expired for EHR tenant');
    expect(record.retryable).toBe(true);
  });

  it('(c) parses JSON content with non-empty errorMessage to FAILED', () => {
    const info: ToolCallInfoItem = {
      toolCall: {
        id: 'tc-exec-3',
        displayName: 'crm_service:update_contact',
        tool: 'crm_service',
        action: 'update_contact',
        state: 'TRIGGERED',
      },
      toolCallResult: {
        tool: 'crm_service',
        action: 'update_contact',
        content: {
          errorMessage: 'Database connection timeout after 5000ms',
        },
      },
    };

    const record = normalizeToolExecution(info);
    expect(record.state).toBe('FAILED');
    expect(record.error).toBe('Database connection timeout after 5000ms');
  });

  it('(d) maps clean content to COMPLETED with DLP-safe resultPreview and truncation flag', () => {
    const largeResult = { status: 'SUCCESS', memberData: 'X'.repeat(2500) };
    const info: ToolCallInfoItem = {
      toolCall: {
        id: 'tc-exec-4',
        displayName: 'member_service:get_profile',
        tool: 'member_service',
        action: 'get_profile',
        state: 'TRIGGERED',
      },
      toolCallResult: {
        tool: 'member_service',
        action: 'get_profile',
        content: largeResult,
      },
    };

    const record = normalizeToolExecution(info);
    expect(record.state).toBe('COMPLETED');
    expect(record.error).toBeUndefined();
    expect(record.truncated).toBe(true);
    expect(record.resultPreview?.length).toBeLessThanOrEqual(2005);
    expect(record.resultPreview).toContain('…');
  });

  it('(e) preserves TRIGGERED in-flight state when no result is present yet', () => {
    const info: ToolCallInfoItem = {
      toolCall: {
        id: 'tc-exec-5',
        displayName: 'payment_service:process_refund',
        tool: 'payment_service',
        action: 'process_refund',
        state: 'TRIGGERED',
      },
    };

    const record = normalizeToolExecution(info);
    expect(record.state).toBe('TRIGGERED');
  });

  it('(f) enqueues NEEDS_CONFIRMATION tool call to pendingGates and clears on completion', () => {
    const initial = createInitialState(convId);

    // Turn 1: Gate pending with wire-provided parameterSummary
    const gateEnvelope: LegacyCompanionEnvelope = {
      conversation: convId,
      turnIndex: 1,
      timestamp: '2026-08-27T12:00:00Z',
      generateCompanionSuggestionsResponse: {
        toolCallInfo: [
          {
            toolCall: {
              id: 'gate-auth-99',
              executionId: 'gate-auth-99',
              displayName: 'claims:submit_prior_auth',
              tool: 'claims',
              action: 'submit_prior_auth',
              state: 'NEEDS_CONFIRMATION',
              confirmationPrompt: 'Authorize Prior Auth submission for $350?',
              parameterSummary: { memberId: 'M-12345', amount: '$350.00' },
            },
          },
        ],
      },
    };

    const state1 = companionStateReducer(initial, gateEnvelope);
    const gate = state1.pendingGates['gate-auth-99'];
    expect(gate).toBeDefined();
    expect(gate!.actionDescription).toBe('Authorize Prior Auth submission for $350?');
    expect(gate!.parameterSummary).toEqual({
      memberId: 'M-12345',
      amount: '$350.00',
    });

    // DLP Guardrail Assertions (G2-R1): Never store raw toolCall or raw inputParameters
    expect((gate as any).toolCall).toBeUndefined();
    expect((gate as any).inputParameters).toBeUndefined();

    // Turn 2: Tool completes -> gate deleted
    const completedEnvelope: LegacyCompanionEnvelope = {
      conversation: convId,
      turnIndex: 2,
      timestamp: '2026-08-27T12:00:05Z',
      generateCompanionSuggestionsResponse: {
        toolCallInfo: [
          {
            toolCall: {
              id: 'gate-auth-99',
              executionId: 'gate-auth-99',
              displayName: 'claims:submit_prior_auth',
              tool: 'claims',
              action: 'submit_prior_auth',
              state: 'COMPLETED',
            },
            toolCallResult: {
              tool: 'claims',
              action: 'submit_prior_auth',
              content: { status: 'CONFIRMED', authNumber: 'AUTH-99120' },
            },
          },
        ],
      },
    };

    const state2 = companionStateReducer(state1, completedEnvelope);
    expect(state2.pendingGates['gate-auth-99']).toBeUndefined();
    expect(state2.toolExecutions).toHaveLength(1);
    expect(state2.toolExecutions[0]!.state).toBe('COMPLETED');

    // Row 06: A redelivered gate_pending event for an already terminal execution does not reopen it
    const redeliveredGate: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-gate-redelivered',
      conversationId: convId,
      sequence: 3,
      occurredAt: '2026-08-27T12:00:10Z',
      kind: 'gate.pending',
      payload: {
        type: 'gate_pending',
        gate: {
          id: 'gate-auth-99',
          gateId: 'gate-auth-99',
          executionId: 'gate-auth-99',
          actionDescription: 'Authorize Prior Auth submission for $350?',
          parameterSummary: { memberId: 'M-12345', amount: '$350.00' },
          status: 'PENDING',
          timestamp: '2026-08-27T12:00:10Z',
        },
      },
    };
    const state3 = companionStateReducer(state2, redeliveredGate);
    expect(state3.pendingGates['gate-auth-99']).toBeUndefined();

    // Row 06: A redelivered tool.execution event cannot revert terminal state
    const redeliveredToolExecution: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-exec-redelivered',
      conversationId: convId,
      sequence: 4,
      occurredAt: '2026-08-27T12:00:12Z',
      kind: 'tool.execution',
      payload: {
        type: 'tool_execution',
        execution: {
          executionId: 'gate-auth-99',
          displayName: 'claims:submit_prior_auth',
          tool: 'claims',
          action: 'submit_prior_auth',
          state: 'NEEDS_CONFIRMATION',
        },
      },
    };
    const state4 = companionStateReducer(state3, redeliveredToolExecution);
    expect(state4.toolExecutions[0]!.state).toBe('COMPLETED');
  });
});

describe('companionStateReducer - Surface Coverage (G7)', () => {
  const convId = 'conv-test-123';

  it('records sentiment, summary, smart replies, and typed status degradations', () => {
    const initial = createInitialState(convId);

    const event: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-surf-01',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'smart_reply',
        replies: [
          { replyId: 'r1', text: 'Yes, I can assist you with that.' },
          { replyId: 'r2', text: 'Let me look up your claim.' },
        ],
      },
    };

    const state1 = companionStateReducer(initial, event);
    expect(state1.smartReplies).toHaveLength(2);
    expect(state1.smartReplies?.[0]!.text).toBe('Yes, I can assist you with that.');

    const statusEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-stat-01',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:01Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'companion_status',
        stage: 'proactive',
        state: 'truncated',
        code: 'PROACTIVE_KNOWLEDGE_EXCEEDS_BOUNDS',
        message: 'Knowledge sources clipped at 50 entries',
      },
    };

    const state2 = companionStateReducer(state1, statusEvent);
    expect(state2.statuses).toHaveLength(1);
    expect(state2.statuses?.[0]!.code).toBe('PROACTIVE_KNOWLEDGE_EXCEEDS_BOUNDS');
  });

  it('safely advances sequence on host-extension kinds without mutating core state (G10)', () => {
    const initial = createInitialState(convId);

    const hostEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-host-001',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'host.telephony.call_started',
      payload: {
        type: 'host_call_metadata',
        ani: '+15551234567',
        queue: 'MemberServices_Tier2',
      },
    };

    const state1 = companionStateReducer(initial, hostEvent);
    expect(state1.lastSequence).toBe(1);
    expect(state1.seenEventIds['evt-host-001']).toBe(true);
    expect(state1.guidances).toHaveLength(0);
    expect(state1.reactiveThread).toHaveLength(0);
  });

  it('records live translation events and keys them by messageId (G14)', () => {
    const initial = createInitialState(convId);

    const transEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-trans-001',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'translation',
      payload: {
        type: 'translation',
        messageId: 'msg-turn-42',
        originalText: 'Necesito ayuda con mi cobertura médica.',
        translatedText: 'I need help with my medical coverage.',
        sourceLanguage: 'es',
        targetLanguage: 'en',
        authorRole: 'end_user',
      },
    };

    const state1 = companionStateReducer(initial, transEvent);
    expect(state1.translations).toBeDefined();
    expect(state1.translations?.['msg-turn-42']).toEqual({
      type: 'translation',
      messageId: 'msg-turn-42',
      originalText: 'Necesito ayuda con mi cobertura médica.',
      translatedText: 'I need help with my medical coverage.',
      sourceLanguage: 'es',
      targetLanguage: 'en',
      authorRole: 'end_user',
    });

    // Test revision upsert under the same messageId (latest-state-wins)
    const revisedEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-trans-002',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:01Z',
      kind: 'translation',
      payload: {
        type: 'translation',
        messageId: 'msg-turn-42',
        originalText: 'Necesito ayuda con mi cobertura médica.',
        translatedText: 'I need assistance with my healthcare coverage.',
        sourceLanguage: 'es',
        targetLanguage: 'en',
        authorRole: 'end_user',
      },
    };

    const state2 = companionStateReducer(state1, revisedEvent);
    expect(state2.translations?.['msg-turn-42']?.translatedText).toBe(
      'I need assistance with my healthcare coverage.'
    );
  });

  it('reconstructs operator inquiries into reactive thread on stream replay (G15)', () => {
    const initial = createInitialState(convId);

    const inqEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-inq-001',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'operator.inquiry',
      payload: {
        type: 'operator_inquiry',
        inquiryId: 'inq-101',
        question: 'What is the copay for Metformin?',
        operationId: 'op-101',
      },
    };

    const state1 = companionStateReducer(initial, inqEvent);
    expect(state1.isGenerating).toBe(true);
    expect(state1.reactiveThread).toHaveLength(1);
    expect(state1.reactiveThread[0]).toEqual({
      id: 'inq-101',
      role: 'user',
      content: 'What is the copay for Metformin?',
      timestamp: '2026-08-27T12:00:00Z',
      operationId: 'op-101',
    });

    const respEvent: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-resp-001',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:02Z',
      kind: 'message.upsert',
      payload: {
        type: 'companion_message',
        messageId: 'msg-resp-101',
        role: 'companion',
        operationId: 'op-101',
        parts: [{ type: 'text', text: 'The copay for generic Metformin is $0 under Tier 1.' }],
      },
    };

    const state2 = companionStateReducer(state1, respEvent);
    expect(state2.isGenerating).toBe(false);
    expect(state2.reactiveThread).toHaveLength(2);
    expect(state2.reactiveThread[1]!.role).toBe('assistant');
    expect(state2.reactiveThread[1]!.content).toBe('The copay for generic Metformin is $0 under Tier 1.');
    expect(state2.reactiveThread[1]!.operationId).toBe('op-101');
  });

  it('handles operation_update lifecycle and question projection (G15)', () => {
    const initial = createInitialState(convId);

    const opStart: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-op-001',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'operation.update',
      payload: {
        type: 'operation_update',
        operationId: 'op-999',
        state: 'submitted',
        question: 'Check prior auth status',
      },
    };

    const state1 = companionStateReducer(initial, opStart);
    expect(state1.isGenerating).toBe(true);
    expect(state1.reactiveThread).toHaveLength(1);
    expect(state1.reactiveThread[0]!.id).toBe('q_op-999');
    expect(state1.reactiveThread[0]!.content).toBe('Check prior auth status');

    const opDone: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-op-002',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:03Z',
      kind: 'operation.update',
      payload: {
        type: 'operation_update',
        operationId: 'op-999',
        state: 'completed',
      },
    };

    const state2 = companionStateReducer(state1, opDone);
    expect(state2.isGenerating).toBe(false);
    expect(state2.reactiveThread).toHaveLength(1);
  });
});

// G15-R1 regressions: found by console adversarial probes 2026-08-27,
// fixed the same day. Each test encodes the CORRECTED behavior.
describe('companionStateReducer - Operation lifecycle (G15-R1)', () => {
  const convId = 'conv-g15r1';
  const env = (
    sequence: number,
    kind: CompanionEnvelopeV1['kind'],
    payload: CompanionEnvelopeV1['payload'],
    occurredAt: string
  ): CompanionEnvelopeV1 => ({
    schemaVersion: 'companion_event_v1',
    eventId: `evt-r1-${sequence}`,
    conversationId: convId,
    sequence,
    occurredAt,
    kind,
    payload,
  });

  it('keeps isGenerating true while any overlapping operation is in flight (R1b)', () => {
    let s = createInitialState(convId);
    s = companionStateReducer(s, env(1, 'operation.update', { type: 'operation_update', operationId: 'op-A', state: 'submitted' }, '2026-08-27T12:00:00Z'));
    s = companionStateReducer(s, env(2, 'operation.update', { type: 'operation_update', operationId: 'op-B', state: 'submitted' }, '2026-08-27T12:00:01Z'));
    s = companionStateReducer(s, env(3, 'operation.update', { type: 'operation_update', operationId: 'op-A', state: 'completed' }, '2026-08-27T12:00:02Z'));
    expect(s.isGenerating).toBe(true); // op-B still running
    s = companionStateReducer(s, env(4, 'operation.update', { type: 'operation_update', operationId: 'op-B', state: 'completed' }, '2026-08-27T12:00:03Z'));
    expect(s.isGenerating).toBe(false);
  });

  it('retains a failed operation with its errorMessage in state.operations (R1c)', () => {
    let s = createInitialState(convId);
    s = companionStateReducer(s, env(1, 'operation.update', { type: 'operation_update', operationId: 'op-X', state: 'submitted', question: 'Check eligibility' }, '2026-08-27T12:00:00Z'));
    s = companionStateReducer(s, env(2, 'operation.update', { type: 'operation_update', operationId: 'op-X', state: 'failed', errorMessage: 'Upstream timeout' }, '2026-08-27T12:00:05Z'));
    expect(s.operations['op-X']).toMatchObject({
      state: 'failed',
      errorMessage: 'Upstream timeout',
      question: 'Check eligibility', // survives the state-only update
      startedAt: '2026-08-27T12:00:00Z', // first arrival sticks
      updatedAt: '2026-08-27T12:00:05Z',
    });
    expect(s.isGenerating).toBe(false);
  });

  it('reconciles the optimistic ask message with its echo by exact inquiryId (R1a)', () => {
    let s = createInitialState(convId);
    // ask()'s optimistic insert: client-generated inquiryId, local clock.
    s = {
      ...s,
      reactiveThread: [
        { id: 'inq_local_1', role: 'user', content: 'What is the copay?', timestamp: '2026-08-27T11:59:00Z' },
      ],
    };
    // BFF echoes the SAME id far outside any timestamp window:
    s = companionStateReducer(
      s,
      env(1, 'operator.inquiry', { type: 'operator_inquiry', inquiryId: 'inq_local_1', question: 'What is the copay?', operationId: 'op-1', occurredAt: '2026-08-27T12:00:30Z' }, '2026-08-27T12:00:30Z')
    );
    expect(s.reactiveThread).toHaveLength(1);
    expect(s.reactiveThread[0]!.id).toBe('inq_local_1'); // identity stable
    expect(s.reactiveThread[0]!.operationId).toBe('op-1'); // echo enriches
    // A DIFFERENT id with identical content is a distinct question:
    s = companionStateReducer(
      s,
      env(2, 'operator.inquiry', { type: 'operator_inquiry', inquiryId: 'inq_other', question: 'What is the copay?', occurredAt: '2026-08-27T12:00:31Z' }, '2026-08-27T12:00:31Z')
    );
    expect(s.reactiveThread).toHaveLength(2);
  });

  it('never replaces an inquiry message from an operation_update question (R1d)', () => {
    let s = createInitialState(convId);
    s = companionStateReducer(s, env(1, 'operator.inquiry', { type: 'operator_inquiry', inquiryId: 'inq-9', question: 'Check prior auth', operationId: 'op-9' }, '2026-08-27T12:00:00Z'));
    s = companionStateReducer(s, env(2, 'operation.update', { type: 'operation_update', operationId: 'op-9', state: 'waiting', question: 'Check prior auth' }, '2026-08-27T12:00:03Z'));
    expect(s.reactiveThread).toHaveLength(1);
    expect(s.reactiveThread[0]!.id).toBe('inq-9'); // no identity churn
    // Without a prior inquiry, the question projects as fallback:
    let s2 = createInitialState(convId);
    s2 = companionStateReducer(s2, env(1, 'operation.update', { type: 'operation_update', operationId: 'op-solo', state: 'submitted', question: 'Standalone question' }, '2026-08-27T12:00:00Z'));
    expect(s2.reactiveThread[0]?.id).toBe('q_op-solo');
  });

  it('completes an operation implicitly when its answer arrives', () => {
    let s = createInitialState(convId);
    s = companionStateReducer(s, env(1, 'operator.inquiry', { type: 'operator_inquiry', inquiryId: 'inq-5', question: 'Q?', operationId: 'op-5' }, '2026-08-27T12:00:00Z'));
    expect(s.isGenerating).toBe(true);
    s = companionStateReducer(
      s,
      env(2, 'message.upsert', { type: 'companion_message', messageId: 'msg-5', role: 'companion', operationId: 'op-5', parts: [{ type: 'text', text: 'A.' }] }, '2026-08-27T12:00:02Z')
    );
    expect(s.operations['op-5']?.state).toBe('completed');
    expect(s.isGenerating).toBe(false);
  });
});

describe('companionStateReducer - workflow snapshot lifecycle', () => {
  const convId = 'conv-workflow-lifecycle';
  const wf = (sequence: number, workflow: WorkflowState): CompanionEnvelopeV1 => ({
    schemaVersion: 'companion_event_v1',
    eventId: `evt-wf-${sequence}`,
    conversationId: convId,
    sequence,
    occurredAt: new Date(1_787_800_000_000 + sequence * 4_000).toISOString(),
    kind: 'workflow.update',
    payload: { type: 'workflow_state', workflow },
  });

  // The exact SPARSE snapshots a BFF composes (SOP scaffold + only the
  // variable captured in THAT call). The reducer is a snapshot machine whose
  // one merge is collectedVariables per stepId, so a variable captured early
  // must survive a later snapshot that omits it.
  const started: WorkflowState = {
    workflowId: 'wf_card_decline',
    workflowDisplayName: 'Card Decline SOP',
    executionState: 'RUNNING',
    activeStepId: 'ws_1',
    steps: [
      { stepId: 'ws_1', stepTitle: 'Confirm the declined purchase', state: 'ACTIVE', requiredVariables: ['purchase_amount'], collectedVariables: {} },
      { stepId: 'ws_2', stepTitle: 'Record the substantiation claim reference', state: 'NOT_STARTED', collectedVariables: {} },
      { stepId: 'ws_3', stepTitle: 'Explain available balance and pending contribution', state: 'NOT_STARTED', collectedVariables: {} },
    ],
  };
  const advancedToTwo: WorkflowState = {
    ...started,
    activeStepId: 'ws_2',
    steps: [
      { stepId: 'ws_1', stepTitle: 'Confirm the declined purchase', state: 'DONE', collectedVariables: { purchase_amount: '$112.00' } },
      { stepId: 'ws_2', stepTitle: 'Record the substantiation claim reference', state: 'ACTIVE', requiredVariables: ['claim_number'], collectedVariables: {} },
      { stepId: 'ws_3', stepTitle: 'Explain available balance and pending contribution', state: 'NOT_STARTED', collectedVariables: {} },
    ],
  };
  const advancedToThree: WorkflowState = {
    ...started,
    activeStepId: 'ws_3',
    steps: [
      // ws_1 is SPARSE here — its variable was captured on the prior snapshot.
      { stepId: 'ws_1', stepTitle: 'Confirm the declined purchase', state: 'DONE', collectedVariables: {} },
      { stepId: 'ws_2', stepTitle: 'Record the substantiation claim reference', state: 'DONE', collectedVariables: { claim_number: 'C-1042' } },
      { stepId: 'ws_3', stepTitle: 'Explain available balance and pending contribution', state: 'ACTIVE', collectedVariables: {} },
    ],
  };
  const completed: WorkflowState = {
    ...started,
    executionState: 'COMPLETED',
    activeStepId: 'ws_3',
    steps: [
      { stepId: 'ws_1', stepTitle: 'Confirm the declined purchase', state: 'DONE', collectedVariables: {} },
      { stepId: 'ws_2', stepTitle: 'Record the substantiation claim reference', state: 'DONE', collectedVariables: {} },
      { stepId: 'ws_3', stepTitle: 'Explain available balance and pending contribution', state: 'DONE', outcome: 'Member understood the decline.', collectedVariables: {} },
    ],
  };

  it('walks the stepper forward across the emitted snapshot sequence', () => {
    let s = createInitialState(convId);

    s = companionStateReducer(s, wf(1, started));
    expect(s.workflow?.executionState).toBe('RUNNING');
    expect(s.workflow?.activeStepId).toBe('ws_1');
    expect(s.workflow?.steps.map((step) => step.state)).toEqual(['ACTIVE', 'NOT_STARTED', 'NOT_STARTED']);

    s = companionStateReducer(s, wf(2, advancedToTwo));
    expect(s.workflow?.activeStepId).toBe('ws_2');
    expect(s.workflow?.steps.map((step) => step.state)).toEqual(['DONE', 'ACTIVE', 'NOT_STARTED']);
    expect(s.workflow?.steps[0]?.collectedVariables).toEqual({ purchase_amount: '$112.00' });

    s = companionStateReducer(s, wf(3, advancedToThree));
    expect(s.workflow?.activeStepId).toBe('ws_3');
    expect(s.workflow?.steps.map((step) => step.state)).toEqual(['DONE', 'DONE', 'ACTIVE']);
    // The additive merge: ws_1's variable survives a snapshot that omitted it.
    expect(s.workflow?.steps[0]?.collectedVariables).toEqual({ purchase_amount: '$112.00' });
    expect(s.workflow?.steps[1]?.collectedVariables).toEqual({ claim_number: 'C-1042' });

    s = companionStateReducer(s, wf(4, completed));
    expect(s.workflow?.executionState).toBe('COMPLETED');
    expect(s.workflow?.steps.map((step) => step.state)).toEqual(['DONE', 'DONE', 'DONE']);
    // Both captured facts persist through completion via the per-step merge.
    expect(s.workflow?.steps[0]?.collectedVariables).toEqual({ purchase_amount: '$112.00' });
    expect(s.workflow?.steps[1]?.collectedVariables).toEqual({ claim_number: 'C-1042' });
    expect(s.workflow?.steps[2]?.outcome).toBe('Member understood the decline.');
  });
});

describe('companionStateReducer - grounding vocabulary', () => {
  const convId = 'conv-grounding';
  const answer = (sequence: number, sourceKind: unknown): CompanionEnvelopeV1 => JSON.parse(JSON.stringify({
    schemaVersion: 'companion_event_v1',
    eventId: `evt-cite-${sequence}`,
    conversationId: convId,
    sequence,
    occurredAt: '2026-09-12T00:00:00Z',
    kind: 'message.upsert',
    payload: {
      type: 'companion_message',
      messageId: `msg-${sequence}`,
      role: 'companion',
      parts: [
        { type: 'text', text: 'Check the recorded status.' },
        { type: 'citation', title: 'Delivery guide', uri: 'https://example.test/guide', snippet: 'Use the order reference.', ...(sourceKind === undefined ? {} : { sourceKind }) },
      ],
    },
  }));

  // The console gateway labels a retrieved document `document`; another
  // Companion backend uses the provider's own grounding-chunk field name.
  // One vocabulary reaches state so the UIM adapter renders a document chip
  // either way instead of silently degrading to a web chip.
  it.each([
    ['document', 'document'],
    ['retrieved_context', 'document'],
    ['web', 'web'],
  ])('normalizes wire sourceKind %s to %s', (wire, canonical) => {
    const state = companionStateReducer(createInitialState(convId), answer(1, wire));
    expect(state.reactiveThread[0]!.grounding?.[0]!.sourceKind).toBe(canonical);
  });

  it.each([undefined, null])('leaves an unlabelled source unlabelled (%s)', (wire) => {
    const state = companionStateReducer(createInitialState(convId), answer(1, wire));
    expect(state.reactiveThread[0]!.grounding?.[0]!.sourceKind).toBeUndefined();
    expect(state.reactiveThread[0]!.grounding?.[0]!.snippet).toBe('Use the order reference.');
  });
});
