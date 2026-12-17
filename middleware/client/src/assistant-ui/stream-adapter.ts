/**
 * @gecx/companion-kit/assistant-ui Stream Adapter
 * 
 * Translates reactive companion messages, grounded source citations, and
 * server-side tool execution telemetry into standard ThreadMessageLike parts
 * for @assistant-ui/react (0.15.x).
 */

import type { ThreadMessageLike } from '@assistant-ui/react';
import type { ReactiveMessage, ToolExecutionRecord, ToolCallSpec } from '../core/types.js';

export function formatToolExecutionsMarkdown(toolExecutions?: Array<ToolExecutionRecord | ToolCallSpec>): string {
  if (!toolExecutions || toolExecutions.length === 0) return '';
  const lines = toolExecutions.map((exec) => {
    const statusLabel = exec.state === 'FAILED' ? `FAILED: ${exec.error || 'Error'}` : exec.state;
    return `\`${exec.displayName || exec.tool}\` — ${statusLabel}`;
  });
  return '\n\n**Tool Executions**\n' + lines.join('\n');
}

export function formatCitationsMarkdown(grounding?: Array<{ title: string; uri?: string }>): string {
  if (!grounding || grounding.length === 0) return '';
  const items = grounding.map((g) => (g.uri ? `- [${g.title}](${g.uri})` : `- ${g.title}`));
  return '\n\n**Sources**\n' + items.join('\n');
}

export function reactiveMessageToMarkdown(msg: ReactiveMessage): string {
  const text = msg.content || '';
  const citations = formatCitationsMarkdown(msg.grounding);
  const tools = formatToolExecutionsMarkdown(msg.toolExecutions || msg.toolCalls);
  return `${text}${citations}${tools}`;
}

export function convertReactiveMessageToThreadMessageLike(
  msg: ReactiveMessage
): ThreadMessageLike {
  return {
    id: msg.id,
    role: msg.role === 'assistant' ? 'assistant' : 'user',
    content: [
      {
        type: 'text',
        text: reactiveMessageToMarkdown(msg),
      },
    ],
  };
}
