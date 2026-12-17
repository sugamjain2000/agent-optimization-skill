// @vitest-environment jsdom
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { initUimConnector } from '../src/uim/connector.js';
import { loadUiModule } from '../src/uim/moduleRuntime.js';

vi.mock('../src/uim/moduleRuntime.js', () => ({ loadUiModule: vi.fn() }));

const CONVERSATION = 'projects/p/locations/us/conversations/voice-test';
const PROFILE = 'projects/p/locations/us/conversationProfiles/prof';

class FakeConnector {
  static last: FakeConnector | undefined;
  init = vi.fn(async () => undefined);
  subscribeToEventBasedConversation = vi.fn();
  unsubscribeFromEventBasedConversation = vi.fn();
  setAuthToken = vi.fn();
  disconnect = vi.fn();
  constructor() {
    FakeConnector.last = this;
  }
}

beforeEach(() => {
  window.UiModulesConnector = FakeConnector as unknown as typeof window.UiModulesConnector;
  vi.mocked(loadUiModule).mockResolvedValue();
});
afterEach(() => {
  delete window.UiModulesConnector;
  vi.restoreAllMocks();
});

test('init loads the module assets and initializes with the documented config', async () => {
  const handle = initUimConnector({
    conversationProfileName: PROFILE,
    authToken: 'session-token',
    channel: 'voice',
  });
  await handle.ready;
  expect(loadUiModule).toHaveBeenCalledOnce();
  expect(FakeConnector.last!.init).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      channel: 'voice',
      agentDesktop: 'Custom',
      conversationProfileName: PROFILE,
      apiConfig: {
        authToken: 'session-token',
        customApiEndpoint: `${window.location.origin}/api/v1/uim/df`,
      },
      eventBasedConfig: {
        notifierServerEndpoint: `${window.location.origin}/api/v1/uim`,
        library: 'SocketIo',
      },
    })
  );
  // init carries no conversation; subscribe is a separate later call.
  expect(FakeConnector.last!.subscribeToEventBasedConversation).not.toHaveBeenCalled();
});

test('init forces connector channel to voice even when chat channel is passed so Socket.IO events flow', async () => {
  const handle = initUimConnector({
    conversationProfileName: PROFILE,
    authToken: 'session-token',
    channel: 'chat',
    bundleChannel: 'staging',
  });
  await handle.ready;
  expect(loadUiModule).toHaveBeenCalledWith('staging');
  expect(FakeConnector.last!.init).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      channel: 'voice',
    })
  );
});


test('subscribe queues until init resolves and unsubscribe detaches', async () => {
  let finishInit!: () => void;
  class Gated extends FakeConnector {
    override init = vi.fn(async () => new Promise<undefined>(done => { finishInit = () => done(undefined); }));
  }
  window.UiModulesConnector = Gated as unknown as typeof window.UiModulesConnector;

  const handle = initUimConnector({
    conversationProfileName: PROFILE,
    authToken: 'session-token',
  });
  const joined = handle.subscribe(CONVERSATION);
  await vi.waitFor(() => expect(FakeConnector.last?.init).toHaveBeenCalled());
  const gated = FakeConnector.last!;
  expect(gated.subscribeToEventBasedConversation).not.toHaveBeenCalled();
  finishInit();
  await handle.ready;
  await joined;
  await vi.waitFor(() => expect(gated.subscribeToEventBasedConversation)
    .toHaveBeenCalledExactlyOnceWith(CONVERSATION));
  handle.unsubscribe(CONVERSATION);
  await vi.waitFor(() => expect(gated.unsubscribeFromEventBasedConversation)
    .toHaveBeenCalledExactlyOnceWith(CONVERSATION));
});

test('a second subscribe replaces the pending conversation', async () => {
  const handle = initUimConnector({
    conversationProfileName: PROFILE,
    authToken: 'session-token',
  });
  const first = handle.subscribe(CONVERSATION);
  const second = handle.subscribe(CONVERSATION + '-other');
  await handle.ready;
  await expect(first).rejects.toThrow('superseded');
  await second;
  expect(FakeConnector.last!.subscribeToEventBasedConversation)
    .toHaveBeenCalledExactlyOnceWith(CONVERSATION + '-other');
});

test('setAuthToken forwards rotations and dispose unsubscribes and disconnects', async () => {
  const handle = initUimConnector({
    conversationProfileName: PROFILE,
    authToken: 'session-token',
  });
  const joined = handle.subscribe(CONVERSATION);
  await handle.ready;
  await joined;
  handle.setAuthToken('session-token');
  expect(FakeConnector.last!.setAuthToken).not.toHaveBeenCalled();
  handle.setAuthToken('rotated');
  handle.setAuthToken('rotated');
  expect(FakeConnector.last!.setAuthToken).toHaveBeenCalledTimes(1);
  expect(FakeConnector.last!.setAuthToken).toHaveBeenCalledWith('rotated');
  const stale = FakeConnector.last!;
  const unsubscribed = stale.unsubscribeFromEventBasedConversation;
  handle.dispose();
  expect(unsubscribed).toHaveBeenCalledWith(CONVERSATION);
  // The disposed connector is neutered immediately — its bus-facing methods
  // are replaced — while disconnect is deferred so the module's in-flight
  // socket work settles.
  expect(stale.unsubscribeFromEventBasedConversation).not.toBe(unsubscribed);
  expect(stale.disconnect).not.toHaveBeenCalled();
  await vi.waitFor(() => expect(stale.disconnect).toHaveBeenCalledOnce(),
    {timeout: 3000});
});

test('a subscribe that never lands reports failure instead of hanging silently', async () => {
  class Failing extends FakeConnector {
    override subscribeToEventBasedConversation = vi.fn(() => {
      throw new Error('Socket is not initialized');
    });
  }
  window.UiModulesConnector = Failing as unknown as typeof window.UiModulesConnector;
  vi.useFakeTimers();
  try {
    const onError = vi.fn();
    const handle = initUimConnector({
      conversationProfileName: PROFILE,
      authToken: 'session-token',
      onError,
    });
    await handle.ready;
    const failed = handle.subscribe(CONVERSATION);
    const assertion = expect(failed).rejects.toThrow('could not subscribe');
    await vi.advanceTimersByTimeAsync(6_000);
    await assertion;
    expect(onError).toHaveBeenCalledWith(expect.stringContaining(CONVERSATION));
    handle.dispose();
  } finally {
    vi.useRealTimers();
  }
});

test('internal socket-gap joins exhaust recovery and report a terminal failure', async () => {
  vi.useFakeTimers();
  try {
    const join = vi.fn((_name: string) => { throw new Error('Socket is not initialized'); });
    class InternalJoin extends FakeConnector {
      inner = { subscribeToConversation: join, unsubscribeFromConversation: vi.fn() };
      libraries = new Map([['SocketIo', this.inner]]);
    }
    window.UiModulesConnector = InternalJoin as unknown as typeof window.UiModulesConnector;
    const onError = vi.fn();
    const handle = initUimConnector({ conversationProfileName: PROFILE, authToken: 'session-token', onError });
    await handle.ready;
    const inner = (FakeConnector.last as InternalJoin).inner;
    inner.subscribeToConversation(CONVERSATION);
    await vi.advanceTimersByTimeAsync(6_000);
    expect(onError).toHaveBeenCalledExactlyOnceWith(expect.stringContaining(CONVERSATION));
    const attempts = join.mock.calls.length;
    expect(attempts).toBeGreaterThan(1);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(join).toHaveBeenCalledTimes(attempts);
    expect(vi.getTimerCount()).toBe(0);
    handle.dispose();
    await vi.runAllTimersAsync();
  } finally { vi.useRealTimers(); }
});

test.each(['unsubscribe', 'dispose'] as const)('%s cancels internal socket-gap recovery', async action => {
  vi.useFakeTimers();
  try {
    const join = vi.fn((_name: string) => { throw new Error('Socket is not initialized'); });
    class InternalJoin extends FakeConnector {
      inner = { subscribeToConversation: join, unsubscribeFromConversation: vi.fn() };
      libraries = new Map([['SocketIo', this.inner]]);
    }
    window.UiModulesConnector = InternalJoin as unknown as typeof window.UiModulesConnector;
    const onError = vi.fn();
    const handle = initUimConnector({ conversationProfileName: PROFILE, authToken: 'session-token', onError });
    await handle.ready;
    (FakeConnector.last as InternalJoin).inner.subscribeToConversation(CONVERSATION);
    if (action === 'unsubscribe') handle.unsubscribe(CONVERSATION);
    else handle.dispose();
    await vi.advanceTimersByTimeAsync(6_000);
    expect(join).toHaveBeenCalledOnce();
    expect(onError).not.toHaveBeenCalled();
    if (action === 'unsubscribe') handle.dispose();
    await vi.runAllTimersAsync();
  } finally { vi.useRealTimers(); }
});

test('the uim adapter fabricates no module events and imports nothing from core', () => {
  const dir = join(dirname(fileURLToPath(import.meta.url)), '..', 'src', 'uim');
  for (const file of readdirSync(dir).filter(name => name.endsWith('.ts'))) {
    const source = readFileSync(join(dir, file), 'utf8');
    expect(source, `${file} must not dispatch analyze-content events`)
      .not.toMatch(/analyze-content-(requested|response-received)/);
    expect(source, `${file} must not import the reducer`).not.toMatch(/from ['"][^'"]*\/core\//);
  }
});
