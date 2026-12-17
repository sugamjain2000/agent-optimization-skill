// @vitest-environment jsdom
import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import type { AssistantRuntime } from '@assistant-ui/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { HeadlessCompanionClient } from '../src/core/client.js';
import { useClientCompanionChatRuntime } from '../src/assistant-ui/runtime-adapter.js';

let container: HTMLDivElement;
let root: Root;
let runtime: AssistantRuntime;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement('div');
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  Reflect.deleteProperty(globalThis, 'IS_REACT_ACT_ENVIRONMENT');
});

function Probe({ client }: { client: HeadlessCompanionClient }) {
  runtime = useClientCompanionChatRuntime(client);
  return null;
}

function answer(client: HeadlessCompanionClient, content: string) {
  client.ingestEnvelope({
    schemaVersion: 'companion_event_v1', eventId: 'answer', sequence: 1,
    conversationId: client.state.conversationId, occurredAt: '2026-10-19T12:00:00Z',
    kind: 'message.upsert',
    payload: { type: 'companion_message', messageId: 'answer', role: 'companion', parts: [{ type: 'text', text: content }] },
  });
}

test('the client binding receives answers without a parent render and follows reset', async () => {
  const client = new HeadlessCompanionClient({ conversationId: 'chat-runtime' });
  await act(async () => root.render(createElement(Probe, { client })));
  expect(runtime.thread.getState().messages).toEqual([]);
  await act(async () => answer(client, 'The policy is available.'));
  expect(runtime.thread.getState().messages.at(-1)?.content).toEqual([{ type: 'text', text: 'The policy is available.' }]);
  await act(async () => client.reset());
  expect(runtime.thread.getState().messages).toEqual([]);
});

test('switching clients releases the old subscription and displays only the new client', async () => {
  const first = new HeadlessCompanionClient({ conversationId: 'first-chat' });
  const second = new HeadlessCompanionClient({ conversationId: 'second-chat' });
  const unsubscribed = vi.fn();
  const subscribe = first.subscribe.bind(first);
  vi.spyOn(first, 'subscribe').mockImplementation(listener => {
    const stop = subscribe(listener);
    return () => { unsubscribed(); stop(); };
  });
  await act(async () => root.render(createElement(Probe, { client: first })));
  await act(async () => root.render(createElement(Probe, { client: second })));
  expect(unsubscribed).toHaveBeenCalledOnce();
  await act(async () => answer(first, 'Old conversation'));
  expect(runtime.thread.getState().messages).toEqual([]);
  await act(async () => answer(second, 'Current conversation'));
  expect(runtime.thread.getState().messages.at(-1)?.content).toEqual([{ type: 'text', text: 'Current conversation' }]);
});
