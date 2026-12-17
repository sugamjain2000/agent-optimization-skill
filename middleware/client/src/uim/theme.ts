export type UimTheme = 'light' | 'dark' | 'system';

/** Temporary Google v1 adapter: uses only rendered Settings controls.
 * Replace with a public theme input/event when the outer widget exposes one.
 */
export function synchronizeUimTheme(root: HTMLElement, changed: (theme: UimTheme) => void,
  failed: (message: string | null) => void) {
  let desired: UimTheme | undefined;
  let busy = false;
  let disposed = false;
  let initialized = false;
  let observed: UimTheme | undefined;
  const controller = new AbortController();
  const nativeTheme = (): UimTheme | undefined => {
    const container = root.querySelector('.companion-agent-container');
    if (!container) return undefined;
    return container.classList.contains('dark-theme') ? 'dark' : container.classList.contains('system-theme') ? 'system' : 'light';
  };
  const wait = async <T>(read: () => T | null | undefined): Promise<T> => {
    const value = read();
    if (disposed) throw new Error('Disposed');
    if (value) return value;
    return new Promise((resolve, reject) => {
      const finish = (value?: T) => {
        observer.disconnect(); clearTimeout(timer);
        controller.signal.removeEventListener('abort', abort);
        if (value) resolve(value); else reject(new Error('Native theme controls unavailable'));
      };
      const abort = () => finish();
      const observer = new MutationObserver(() => { const value = read(); if (value) finish(value); });
      const timer = setTimeout(() => finish(), 3000);
      observer.observe(document.body, { childList: true, subtree: true, attributes: true });
      controller.signal.addEventListener('abort', abort, { once: true });
    });
  };
  const button = (label: string) => root.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
  const click = (el: HTMLElement) => {
    const wasInert = root.hasAttribute('inert');
    if (wasInert) root.removeAttribute('inert');
    try { el.click(); } finally { if (wasInert) root.setAttribute('inert', ''); }
  };
  const run = async () => {
    if (busy || disposed || !desired) return;
    busy = true;
    const focus = document.activeElement as HTMLElement | null;
    const draft = root.querySelector<HTMLInputElement>('input[aria-label="Say something to your assistant"]');
    const text = draft?.value;
    const selection = draft ? [draft.selectionStart, draft.selectionEnd] : undefined;
    let errored = false;
    let prior: HTMLButtonElement | undefined;
    let select: HTMLElement | undefined;
    try {
      await wait(() => nativeTheme());
      while (!disposed && desired && nativeTheme() !== desired) {
        const target = desired;
        const settings = await wait(() => button('Settings'));
        if (!root.querySelector('companion-agent-runtime-settings')) {
          prior = Array.from(root.querySelectorAll<HTMLButtonElement>('button[aria-pressed="true"]'))
            .find(item => ['Your assistant', 'Tool history'].includes(item.getAttribute('aria-label') ?? ''));
          root.setAttribute('data-uim-theme-syncing', '');
          click(settings);
        }
        select = await wait(() => root.querySelector<HTMLElement>('[data-test-id="theme-select"]'));
        if (select.getAttribute('aria-expanded') !== 'true') click(select);
        const option = await wait(() => {
          const panelId = select?.getAttribute('aria-controls');
          const panel = panelId ? document.getElementById(panelId) : undefined;
          return panel?.querySelector<HTMLElement>(`[role="option"][value="${target}"]`);
        });
        click(option);
        await wait(() => nativeTheme() === target || null);
      }
    } catch {
      errored = true;
      if (!disposed && initialized) failed('Agent Assist theme could not be synchronized. Use its Settings menu.');
    } finally {
      const wasInitialized = initialized;
      if (!disposed) {
        if (select?.getAttribute('aria-expanded') === 'true') select.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
        if (prior?.isConnected) {
          click(prior);
          try {
            if (text !== undefined) {
              const restored = await wait(() => root.querySelector<HTMLInputElement>('input[aria-label="Say something to your assistant"]'));
              restored.value = text;
              restored.dispatchEvent(new Event('input', { bubbles: true }));
              root.removeAttribute('data-uim-theme-syncing');
              if (focus === draft) { restored.focus(); if (selection) restored.setSelectionRange(selection[0] ?? null, selection[1] ?? null); }
            }
          } catch { errored = true; if (!disposed) failed('Agent Assist theme changed, but the previous panel could not be restored.'); }
        }
        if (!disposed) root.removeAttribute('data-uim-theme-syncing');
        if (!disposed && focus !== draft && focus?.isConnected) focus.focus({ preventScroll: true });
      }
      if (!disposed) { root.removeAttribute('data-uim-theme-syncing'); observed = nativeTheme(); initialized = true; }
      busy = false;
      if (!disposed && !errored) failed(null);
      if (!disposed && !errored && desired && desired !== observed) void run();
      else if (!disposed && errored && !wasInitialized && desired && desired !== observed) {
        setTimeout(() => { if (!disposed && desired && nativeTheme() !== desired) void run(); }, 350);
      }
    }
  };
  const observer = new MutationObserver(() => {
    if (disposed || busy || !initialized || !desired) return;
    const value = nativeTheme();
    if (!value) return;
    if (observed === undefined) { observed = value; return; }
    if (value !== observed) {
      observed = value;
      if (root.querySelector('companion-agent-runtime-settings')) {
        desired = value; failed(null); changed(value);
      } else if (value !== desired) {
        void run();
      }
    }
  });
  observer.observe(root, { attributes: true, subtree: true, attributeFilter: ['class'] });
  return {
    update(theme?: UimTheme) {
      desired = theme;
      if (theme && nativeTheme() !== theme) void run();
    },
    dispose() { disposed = true; controller.abort(); observer.disconnect(); root.removeAttribute('data-uim-theme-syncing'); },
  };
}
