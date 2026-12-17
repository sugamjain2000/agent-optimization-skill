import { describe, it, expect } from 'vitest';
import {
  convertReactiveMessageToThreadMessageLike,
  formatToolExecutionsMarkdown,
  formatCitationsMarkdown,
} from '../src/assistant-ui/stream-adapter.js';
import { ReactiveMessage, ToolExecutionRecord } from '../src/core/types.js';

describe('assistant-ui stream adapter', () => {
  it('formats citations and tool executions to clean markdown', () => {
    const citations = [
      { title: 'Benefits Guide 2026', uri: 'https://kb.example.com/benefits' },
      { title: 'Internal Policy SOP' },
    ];
    const mdCitations = formatCitationsMarkdown(citations);
    expect(mdCitations).toContain('- [Benefits Guide 2026](https://kb.example.com/benefits)');
    expect(mdCitations).toContain('- Internal Policy SOP');

    const tools: ToolExecutionRecord[] = [
      {
        executionId: 'exec-1',
        displayName: 'claims_service:waive_fee',
        tool: 'claims_service',
        action: 'waive_fee',
        state: 'COMPLETED',
      },
      {
        executionId: 'exec-2',
        displayName: 'ehr:get_records',
        tool: 'ehr',
        action: 'get_records',
        state: 'FAILED',
        error: 'Timeout',
      },
    ];
    const mdTools = formatToolExecutionsMarkdown(tools);
    expect(mdTools).toContain('`claims_service:waive_fee` — COMPLETED');
    expect(mdTools).toContain('`ehr:get_records` — FAILED: Timeout');
  });

  it('converts ReactiveMessage to valid ThreadMessageLike without fake status reasons', () => {
    const msg: ReactiveMessage = {
      id: 'msg-1',
      role: 'assistant',
      content: 'The deductible is $500.',
      timestamp: '2026-08-27T12:00:00Z',
      grounding: [{ title: 'Benefits Guide', uri: 'https://kb.example.com/benefits' }],
      toolExecutions: [
        {
          executionId: 'tc-1',
          displayName: 'lookup_benefits',
          tool: 'lookup_benefits',
          action: 'lookup',
          state: 'COMPLETED',
        },
      ],
    };

    const threadMsg = convertReactiveMessageToThreadMessageLike(msg);
    expect(threadMsg.id).toBe('msg-1');
    expect(threadMsg.role).toBe('assistant');
    expect(threadMsg.content).toHaveLength(1);
    expect((threadMsg.content[0] as { type: string; text: string }).text).toContain('The deductible is $500.');
    expect((threadMsg.content[0] as { type: string; text: string }).text).toContain('Benefits Guide');
    expect((threadMsg.content[0] as { type: string; text: string }).text).toContain('lookup_benefits');
  });
});
