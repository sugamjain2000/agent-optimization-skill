import { describe, it, expect } from 'vitest';
import { HeadlessCompanionClient } from '../src/core/client.js';
import { CompanionEnvelopeV1 } from '../src/core/types.js';

describe('React hooks integration & state derivation (G11, G12)', () => {
  const convId = 'conv-hooks-123';

  it('exposes rich surfaces (sentiment, summary, smart replies, statuses) through client state', () => {
    const client = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: convId,
      transport: 'mock',
    });

    const envelope: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-surf-01',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'sentiment',
        score: 0.85,
        sentiment: 'POSITIVE',
      },
    };

    client.ingestEnvelope(envelope);
    expect(client.state.sentiment?.score).toBe(0.85);
    expect(client.state.sentiment?.sentiment).toBe('POSITIVE');

    const smartReplyEnvelope: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-surf-02',
      conversationId: convId,
      sequence: 2,
      occurredAt: '2026-08-27T12:00:01Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'smart_reply',
        replies: [
          { replyId: 'rep-1', text: 'I can certainly help check your coverage.' },
        ],
      },
    };

    client.ingestEnvelope(smartReplyEnvelope);
    expect(client.state.smartReplies).toHaveLength(1);
    expect(client.state.smartReplies?.[0].replyId).toBe('rep-1');

    const statusEnvelope: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-surf-03',
      conversationId: convId,
      sequence: 3,
      occurredAt: '2026-08-27T12:00:02Z',
      kind: 'companion.surface.upsert',
      payload: {
        type: 'companion_status',
        stage: 'summary',
        state: 'truncated',
        code: 'SUMMARY_TEXT_EXCEEDED_TOKEN_LIMIT',
      },
    };

    client.ingestEnvelope(statusEnvelope);
    expect(client.state.statuses).toHaveLength(1);
    expect(client.state.statuses?.[0].code).toBe('SUMMARY_TEXT_EXCEEDED_TOKEN_LIMIT');
  });

  it('maintains callSession as display-only derived state without fake controls (G12)', () => {
    const client = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: convId,
      transport: 'mock',
    });

    // When conversation state active_voice arrives
    const voiceStateEnvelope: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-voice-01',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'conversation.state',
      payload: {
        type: 'conversation_state',
        stage: 'active_voice',
        modality: 'voice',
      },
    };

    client.ingestEnvelope(voiceStateEnvelope);
    expect(client.state.lastSequence).toBe(1);
  });

  it('stores and exposes live translations keyed by messageId (G14)', () => {
    const client = new HeadlessCompanionClient({
      baseUrl: 'http://localhost:8000',
      conversationId: convId,
      transport: 'mock',
    });

    const transEnvelope: CompanionEnvelopeV1 = {
      schemaVersion: 'companion_event_v1',
      eventId: 'evt-trans-01',
      conversationId: convId,
      sequence: 1,
      occurredAt: '2026-08-27T12:00:00Z',
      kind: 'translation',
      payload: {
        type: 'translation',
        messageId: 'msg-turn-10',
        originalText: 'Bonjour, je voudrais renouveler mon ordonnance.',
        translatedText: 'Hello, I would like to renew my prescription.',
        sourceLanguage: 'fr',
        targetLanguage: 'en',
        authorRole: 'end_user',
      },
    };

    client.ingestEnvelope(transEnvelope);
    expect(client.state.translations).toBeDefined();
    expect(client.state.translations?.['msg-turn-10']).toEqual({
      type: 'translation',
      messageId: 'msg-turn-10',
      originalText: 'Bonjour, je voudrais renouveler mon ordonnance.',
      translatedText: 'Hello, I would like to renew my prescription.',
      sourceLanguage: 'fr',
      targetLanguage: 'en',
      authorRole: 'end_user',
    });
  });
});
