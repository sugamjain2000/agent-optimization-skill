import { UIM_MODULE_SCRIPTS } from './assets.js';

const ELEMENT = "agent-assist-companion-agent";
const pending = new Map<string, Promise<void>>();
const LOAD_TIMEOUT_MS = 15_000;

function loadScript(src: string): Promise<void> {
  const cached = pending.get(src);
  if (cached) return cached;
  const load = new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      window.clearTimeout(timer);
      script.remove();
      reject(new Error("Agent Assist could not load. Reload to try again."));
    };
    const timer = window.setTimeout(fail, LOAD_TIMEOUT_MS);
    script.src = src;
    script.async = false;
    script.onload = () => { window.clearTimeout(timer); resolve(); };
    script.onerror = fail;
    document.head.append(script);
  }).catch((error: unknown) => { pending.delete(src); throw error; });
  pending.set(src, load);
  return load;
}

/** Load Google's presentation assets only. The connector carries all module
 * traffic; this adapter fabricates no events. */
export async function loadUiModule(bundleChannel: "pinned" | "staging" = "pinned"): Promise<void> {
  const scripts = UIM_MODULE_SCRIPTS[bundleChannel];
  for (const src of scripts) {
    await loadScript(src);
  }
  let timeout: number | undefined;
  try {
    await Promise.race([
      customElements.whenDefined(ELEMENT),
      new Promise<never>((_, reject) => {
        timeout = window.setTimeout(() => reject(new Error("Agent Assist did not initialize. Reload to try again.")), LOAD_TIMEOUT_MS);
      }),
    ]);
  } finally {
    window.clearTimeout(timeout);
  }
}
