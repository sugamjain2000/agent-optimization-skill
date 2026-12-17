// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { mountUim, type UimHost } from '../src/uim/index.js';
import { initUimConnector, type UimConnector } from '../src/uim/connector.js';

vi.mock('../src/uim/connector.js', () => ({ initUimConnector: vi.fn() }));

const CONVERSATION = 'projects/p/locations/us/conversations/voice-test';
const PROFILE = 'projects/p/locations/us/conversationProfiles/prof';
let hosts: UimHost[];
let connector: { ready: Promise<void>;
  subscribe: ReturnType<typeof vi.fn>; unsubscribe: ReturnType<typeof vi.fn>;
  setAuthToken: ReturnType<typeof vi.fn>; dispose: ReturnType<typeof vi.fn> };

beforeEach(() => {
  hosts = [];
  connector = {
    ready: Promise.resolve(),
    subscribe: vi.fn(),
    unsubscribe: vi.fn(),
    setAuthToken: vi.fn(),
    dispose: vi.fn(),
  };
  vi.mocked(initUimConnector).mockReturnValue(connector as UimConnector);
});
afterEach(() => {
  hosts.forEach(host => host.dispose());
  document.body.replaceChildren();
  vi.restoreAllMocks();
});
function root() {
  const node = document.createElement('div');
  document.body.append(node);
  return node;
}
const options = () => ({
  conversationName: CONVERSATION,
  conversationProfileName: PROFILE,
  notifierToken: 'token-1',
});

test('mount initializes the connector without a conversation and subscribes it', async () => {
  const host = mountUim(root(), options());
  hosts.push(host);
  await host.ready;
  expect(initUimConnector).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      conversationProfileName: PROFILE,
      authToken: 'token-1',
    })
  );
  expect(vi.mocked(initUimConnector).mock.calls[0][0]).not.toHaveProperty('conversationName');
  expect(connector.subscribe).toHaveBeenCalledExactlyOnceWith(CONVERSATION);
});

test('mount without a conversation leaves the connector unsubscribed', async () => {
  const { conversationName: _omit, ...idle } = options();
  const host = mountUim(root(), idle);
  hosts.push(host);
  await host.ready;
  expect(connector.subscribe).not.toHaveBeenCalled();
});

test('inert reflects interactive only, and dispose tears down the connector', async () => {
  const node = root();
  const host = mountUim(node, { ...options(), interactive: false });
  hosts.push(host);
  expect(node.hasAttribute('inert')).toBe(true);
  await host.ready;
  host.update({ interactive: true });
  expect(node.hasAttribute('inert')).toBe(false);
  host.update({ notifierToken: 'token-2' });
  expect(connector.setAuthToken).toHaveBeenCalledWith('token-2');
  host.dispose();
  expect(connector.dispose).toHaveBeenCalledOnce();
  expect(node.childElementCount).toBe(0);
});

test('guards the single host and permits remount after disposal', async () => {
  const a = mountUim(root(), options());
  hosts.push(a);
  await a.ready;
  expect(() => mountUim(root(), options())).toThrow('Only one');
  a.dispose();
  const b = mountUim(root(), options());
  hosts.push(b);
  await b.ready;
});

test('disposing during connector init still tears down', async () => {
  let resolve!: () => void;
  connector.ready = new Promise<void>(done => {
    resolve = done;
  });
  const callsBefore = vi.mocked(initUimConnector).mock.calls.length;
  const a = mountUim(root(), options());
  hosts.push(a);
  a.dispose();
  resolve();
  await a.ready;
  // A prior host's teardown window may delay init past the dispose — in that
  // case the connector is never created at all; if it was, it is disposed.
  if (vi.mocked(initUimConnector).mock.calls.length > callsBefore)
    expect(connector.dispose).toHaveBeenCalled();
});

test('reports failed when init does not finish within 20s', async () => {
  vi.useFakeTimers();
  let resolve!: () => void;
  connector.ready = new Promise<void>(done => { resolve = done; });
  const onStatus = vi.fn();
  const a = mountUim(root(), { ...options(), onStatus });
  hosts.push(a);
  await vi.advanceTimersByTimeAsync(20_000);
  expect(onStatus).toHaveBeenLastCalledWith(
    'failed', 'Agent Assist did not finish initializing within 20s');
  resolve();
  vi.useRealTimers();
  await a.ready;
});

test('reports connector failure and can be disposed before retry', async () => {
  const rejected = Promise.reject(new Error('init failed'));
  rejected.catch(() => undefined); // mark handled; the host exposes ready to callers
  connector.ready = rejected;
  const onStatus = vi.fn();
  const a = mountUim(root(), { ...options(), onStatus });
  hosts.push(a);
  await expect(a.ready).rejects.toThrow('init failed');
  expect(onStatus).toHaveBeenLastCalledWith('failed', 'init failed');
  a.dispose();
  connector.ready = Promise.resolve();
  const b = mountUim(root(), options());
  hosts.push(b);
  await b.ready;
});

test('the Companion element asks through analyzeContent and updates channel dynamically', async () => {
  const node = root();
  const host = mountUim(node, options());
  hosts.push(host);
  await host.ready;
  const el = node.querySelector('agent-assist-companion-agent');
  expect(el?.getAttribute('reactive-api')).toBe('ANALYZE_CONTENT');
  expect(el?.getAttribute('channel')).toBe('chat');

  host.update({ channel: 'voice' });
  expect(el?.getAttribute('channel')).toBe('voice');
});

test('forwards suggested-message-selected events with deduplication and cleans up on dispose', async () => {
  const node = root();
  const onSuggestedMessageSelected = vi.fn();
  const busTarget = new EventTarget();
  (window as unknown as { _uiModuleEventTarget?: EventTarget })._uiModuleEventTarget = busTarget;

  const host = mountUim(node, { ...options(), onSuggestedMessageSelected });
  hosts.push(host);
  await host.ready;

  const el = node.querySelector('agent-assist-companion-agent')!;
  const sharedEvent = new CustomEvent('suggested-message-selected', {
    detail: { suggestedMessage: 'I can waive that fee for you right away.' },
    bubbles: true,
  });
  el.dispatchEvent(sharedEvent);
  busTarget.dispatchEvent(sharedEvent);

  expect(onSuggestedMessageSelected).toHaveBeenCalledTimes(1);
  expect(onSuggestedMessageSelected).toHaveBeenCalledWith('I can waive that fee for you right away.');

  host.dispose();
  busTarget.dispatchEvent(
    new CustomEvent('suggested-message-selected', {
      detail: { suggestedMessage: 'Should not fire after dispose' },
    })
  );
  expect(onSuggestedMessageSelected).toHaveBeenCalledTimes(1);
  delete (window as unknown as { _uiModuleEventTarget?: EventTarget })._uiModuleEventTarget;
});

test('assistantCollapsed folds Your assistant until the agent opens its header or the resize handle', async () => {
  const node = root();
  const host = mountUim(node, { ...options(), assistantCollapsed: true });
  hosts.push(host);
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(true);
  expect(node.querySelector('style')?.textContent).toContain('[data-assistant-collapsed]');
  await host.ready;
  const header = document.createElement('div');
  header.className = 'reactive-header';
  const label = document.createElement('span');
  header.append(label);
  node.append(header);
  label.dispatchEvent(new MouseEvent('click', { bubbles: true }));
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(false);
  // An unchanged option leaves the agent's choice alone; a new collapse folds it again.
  host.update({ assistantCollapsed: true });
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(false);
  host.update({ assistantCollapsed: false });
  host.update({ assistantCollapsed: true });
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(true);
  const handle = document.createElement('div');
  handle.className = 'resize-handle';
  node.append(handle);
  handle.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(false);
  host.update({ assistantCollapsed: false });
  host.update({ assistantCollapsed: true });
  host.dispose();
  expect(node.hasAttribute('data-assistant-collapsed')).toBe(false);
});
