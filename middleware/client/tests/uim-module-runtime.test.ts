// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { UIM_MODULE_SCRIPTS } from '../src/uim/assets.js';

beforeEach(() => { vi.resetModules(); vi.useFakeTimers(); });
afterEach(() => { document.head.replaceChildren(); vi.restoreAllMocks(); vi.useRealTimers(); });
const scripts = () => [...document.querySelectorAll<HTMLScriptElement>('script')];

test('loads common before companion and shares the page-level load between mounts', async () => {
  vi.spyOn(customElements, 'whenDefined').mockResolvedValue(HTMLElement);
  const { loadUiModule } = await import('../src/uim/moduleRuntime.js');
  const first = loadUiModule(); const second = loadUiModule();
  expect(scripts()).toHaveLength(1);
  expect(scripts()[0]!.src).toMatch(/\/common\.js$/);
  scripts()[0]!.dispatchEvent(new Event('load'));
  await vi.advanceTimersByTimeAsync(0);
  expect(scripts()).toHaveLength(2);
  expect(scripts()[1]!.src).toMatch(/\/companion_agent\.js$/);
  scripts()[1]!.dispatchEvent(new Event('load'));
  await Promise.all([first, second]);
  expect(scripts().map(script => script.src)).toEqual([...UIM_MODULE_SCRIPTS.pinned]);
  await loadUiModule();
  expect(scripts()).toHaveLength(2);
});

test('removes failed loads from the cache so a retry gets a fresh script', async () => {
  vi.spyOn(customElements, 'whenDefined').mockResolvedValue(HTMLElement);
  const { loadUiModule } = await import('../src/uim/moduleRuntime.js');
  const first = loadUiModule(); const rejected = expect(first).rejects.toThrow('could not load');
  scripts()[0]!.dispatchEvent(new Event('error'));
  await rejected; expect(scripts()).toHaveLength(0);
  const retry = loadUiModule();
  scripts()[0]!.dispatchEvent(new Event('load'));
  await vi.advanceTimersByTimeAsync(0);
  scripts()[1]!.dispatchEvent(new Event('load'));
  await retry;
});

test('bounds a stalled script load and an undefined native element', async () => {
  const { loadUiModule } = await import('../src/uim/moduleRuntime.js');
  const first = loadUiModule(); const rejected = expect(first).rejects.toThrow('could not load');
  await vi.advanceTimersByTimeAsync(15_000); await rejected;
  expect(scripts()).toHaveLength(0);
  vi.spyOn(customElements, 'whenDefined').mockReturnValue(new Promise(() => {}));
  const retry = loadUiModule(); const rejectedElement = expect(retry).rejects.toThrow('did not initialize');
  scripts()[0]!.dispatchEvent(new Event('load')); await vi.advanceTimersByTimeAsync(0);
  scripts()[1]!.dispatchEvent(new Event('load')); await vi.advanceTimersByTimeAsync(15_000);
  await rejectedElement;
});
