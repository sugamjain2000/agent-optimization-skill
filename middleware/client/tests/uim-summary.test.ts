// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { synchronizeUimSummary } from '../src/uim/summary.js';

const conversation = 'projects/p/locations/us/conversations/replay';
let bus: EventTarget;
let dispatch: ReturnType<typeof vi.fn<(name: string, event: { detail: unknown }) => void>>;
let controller: ReturnType<typeof synchronizeUimSummary>;
function event(name: string, detail: unknown) {
  bus.dispatchEvent(new CustomEvent(name, { detail }));
}
beforeEach(() => {
  bus = document.createElement('div');
  dispatch = vi.fn((name, { detail }) => event(name, detail));
  controller = synchronizeUimSummary({ _uiModuleEventTarget: bus, dispatchAgentAssistEvent: dispatch });
});
afterEach(() => controller.dispose());

test('waits for native initialization and requests a completed result once', async () => {
  controller.update(conversation, { key: 'result-1', request: { latestMessage: 'cursor-1' } });
  await Promise.resolve();
  expect(dispatch).not.toHaveBeenCalled();
  event('conversation-initialized', { conversation: { name: conversation } });
  expect(dispatch).not.toHaveBeenCalled(); // finish the native event subscribers first.
  await Promise.resolve();
  expect(dispatch).toHaveBeenCalledExactlyOnceWith('conversation-summarization-requested', {
    detail: { conversationName: conversation, nonce: expect.any(String), request: { latestMessage: 'cursor-1' } },
  });
  event('conversation-summarization-received', { conversationName: conversation, response: { summary: { answerRecord: 'result-1' } } });
  controller.update(conversation, { key: 'result-1' });
  event('conversation-initialized', { conversation: { name: conversation } });
  await Promise.resolve();
  expect(dispatch).toHaveBeenCalledTimes(1);
  controller.update(conversation, { key: 'result-2' });
  await Promise.resolve();
  expect(dispatch).toHaveBeenCalledTimes(2);
});

test('native refresh can fulfill a ready result without an extra automatic request', async () => {
  event('conversation-initialized', { conversation: { name: conversation } });
  event('conversation-summarization-requested', { conversationName: conversation, nonce: 'native' });
  controller.update(conversation, { key: 'result-1' });
  await Promise.resolve();
  expect(dispatch).not.toHaveBeenCalled();
  event('conversation-summarization-received', { conversationName: conversation, nonce: 'native', response: { summary: { answerRecord: 'result-1' } } });
  await Promise.resolve();
  expect(dispatch).not.toHaveBeenCalled();
});

test('switching or disposing cancels queued requests for the old conversation', async () => {
  event('conversation-initialized', { conversation: { name: conversation } });
  controller.update(conversation, { key: 'old' });
  controller.update('another', undefined);
  await Promise.resolve();
  expect(dispatch).not.toHaveBeenCalled();
  controller.update(conversation, { key: 'old' });
  controller.dispose();
  await Promise.resolve();
  expect(dispatch).not.toHaveBeenCalled();
});

test('a remount after rewind does not request the removed result', async () => {
  event('conversation-initialized', { conversation: { name: conversation } });
  controller.update(conversation, { key: 'old' });
  await Promise.resolve();
  controller.dispose();
  controller = synchronizeUimSummary({ _uiModuleEventTarget: bus, dispatchAgentAssistEvent: dispatch });
  controller.update(conversation, undefined);
  event('conversation-initialized', { conversation: { name: conversation } });
  await Promise.resolve();
  expect(dispatch).toHaveBeenCalledTimes(1);
  controller.update(conversation, { key: 'new' });
  await Promise.resolve();
  expect(dispatch).toHaveBeenCalledTimes(2);
});
