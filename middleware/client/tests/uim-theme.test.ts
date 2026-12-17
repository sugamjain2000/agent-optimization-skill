// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest';
import { synchronizeUimTheme } from '../src/uim/theme.js';
let dispose = () => {};
afterEach(() => { dispose(); document.body.replaceChildren(); vi.useRealTimers(); });
function fixture() {
  const root = document.createElement('div');
  root.innerHTML = '<div class="companion-agent-container"></div><button aria-label="Settings"></button><companion-agent-runtime-settings><button data-test-id="theme-select" aria-controls="theme-list"></button></companion-agent-runtime-settings>';
  document.body.append(root);
  root.querySelector('[data-test-id]')!.addEventListener('click', () => {
    const panel = document.createElement('div'); panel.id = 'theme-list';
    panel.innerHTML = '<button role="option" value="dark"></button><button role="option" value="light"></button>';
    panel.addEventListener('click', event => {
      root.querySelector('.companion-agent-container')!.className = `companion-agent-container ${(event.target as HTMLElement).getAttribute('value')}-theme`;
      panel.remove();
    });
    document.body.append(panel);
  });
  return root;
}
test('changes native selection, adopts manual changes and leaves other menus alone', async () => {
  const root = fixture(); const change = vi.fn(); const error = vi.fn();
  const adapter = synchronizeUimTheme(root, change, error); dispose = adapter.dispose;
  adapter.update('dark');
  await vi.waitFor(() => expect(root.querySelector('.dark-theme')).not.toBeNull());
  await vi.waitFor(() => expect(error).toHaveBeenLastCalledWith(null));
  expect(change).not.toHaveBeenCalled();
  root.querySelector('.companion-agent-container')!.className = 'companion-agent-container system-theme';
  await vi.waitFor(() => expect(change).toHaveBeenCalledExactlyOnceWith('system'));
  expect(document.getElementById('theme-list')).toBeNull();
});
test('re-applies desired theme instead of overwriting host theme when container resets outside Settings menu', async () => {
  const root = fixture(); const change = vi.fn(); const error = vi.fn();
  const adapter = synchronizeUimTheme(root, change, error); dispose = adapter.dispose;
  adapter.update('dark');
  await vi.waitFor(() => expect(root.querySelector('.dark-theme')).not.toBeNull());
  root.querySelector('companion-agent-runtime-settings')!.remove();
  root.querySelector('button[aria-label="Settings"]')!.addEventListener('click', () => {
    const settingsPanel = document.createElement('companion-agent-runtime-settings');
    settingsPanel.innerHTML = '<button data-test-id="theme-select" aria-controls="theme-list"></button>';
    settingsPanel.querySelector('[data-test-id]')!.addEventListener('click', () => {
      const panel = document.createElement('div'); panel.id = 'theme-list';
      panel.innerHTML = '<button role="option" value="dark"></button><button role="option" value="light"></button>';
      panel.addEventListener('click', event => {
        root.querySelector('.companion-agent-container')!.className = `companion-agent-container ${(event.target as HTMLElement).getAttribute('value')}-theme`;
        panel.remove();
      });
      document.body.append(panel);
    });
    root.append(settingsPanel);
  });
  root.querySelector('.companion-agent-container')!.className = 'companion-agent-container';
  await vi.waitFor(() => expect(root.querySelector('.dark-theme')).not.toBeNull());
  expect(change).not.toHaveBeenCalled();
});
test('synchronizes theme even when host root starts with inert attribute', async () => {
  const root = fixture(); root.setAttribute('inert', '');
  const change = vi.fn(); const error = vi.fn();
  const adapter = synchronizeUimTheme(root, change, error); dispose = adapter.dispose;
  adapter.update('dark');
  await vi.waitFor(() => expect(root.querySelector('.dark-theme')).not.toBeNull());
  expect(root.hasAttribute('inert')).toBe(true);
});
test('bounds missing-control failures and cancels disposed work', async () => {
  vi.useFakeTimers(); const root = document.createElement('div'); document.body.append(root);
  const error = vi.fn(); const adapter = synchronizeUimTheme(root, vi.fn(), error); dispose = adapter.dispose;
  adapter.update('dark'); await vi.advanceTimersByTimeAsync(6500);
  expect(error).toHaveBeenCalledOnce();
  adapter.update('light'); adapter.dispose(); await vi.advanceTimersByTimeAsync(6500);
  expect(error).toHaveBeenCalledOnce();
  expect(root.hasAttribute('data-uim-theme-syncing')).toBe(false);
});
