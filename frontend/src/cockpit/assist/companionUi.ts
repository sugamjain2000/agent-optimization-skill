import { embeddedAssistViewSettings, type AssistRenderer } from "./view-settings";

export type CompanionUiMode = AssistRenderer;

const STORAGE_KEY = "gecx.companion-ui";
const META_NAME = "gecx:companion-ui";

/** Which assist surface the cockpit mounts. Resolution order: explicit host
 * override (replays and tests pin their surface), the operator's persisted
 * localStorage choice, the `<meta>` the gateway stamps into served pages from
 * the same build's `assist_view` default (spec: uim-connector-transport — the
 * stamped layer keeps every surface flag on one transport, so a consumer
 * serving a different composition reaches it without rebuilding), the
 * bundle's own build default (`assist_view.default` from the build's
 * demo.toml), then UIM. There is deliberately no URL parameter:
 * session-param rewrites would strip it mid-flow, and a link must never pick
 * an operator's surface. */
export function resolveCompanionUi(override?: CompanionUiMode | null): CompanionUiMode {
  if (override === "react" || override === "uim") return override;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "react" || stored === "uim") return stored;
  } catch { /* storage may be unavailable */ }
  const served = document.querySelector(`meta[name="${META_NAME}"]`)?.getAttribute("content");
  if (served === "react" || served === "uim") return served;
  const built = embeddedAssistViewSettings();
  if (built) return built.default === "google-ui-modules" ? "uim" : "react";
  return "uim";
}

/** Persist the operator's choice where the resolver reads it. */
export function storeCompanionUi(mode: CompanionUiMode): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, mode);
  } catch { /* storage may be unavailable */ }
}

declare global {
  interface Window {
    loadG3markFullWrapper?: () => Promise<{
      render: (markdown: string) => Promise<string>;
    }>;
  }
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatInlineMarkdown(escaped: string): string {
  return escaped
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/**
 * Render Companion guidance/reactive markdown into clean HTML on the same origin.
 *
 * `companion_agent.js` on `www.gstatic.com` internally attempts to spawn a Web
 * Worker directly from `https://www.gstatic.com/agent-assist-ui-modules/v1/g3mark_worker.js`.
 * Browsers block cross-origin `new Worker` calls with `SecurityError`, causing
 * `companion_agent.js` to fall back to unparsed text unless `loadG3markFullWrapper`
 * is provided on the page origin.
 */
export function renderCompanionMarkdownHtml(markdown: string): string {
  if (!markdown) return "";
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const out: string[] = [];
  let inList = false;

  const closeList = () => {
    if (inList) {
      out.push("</ul>");
      inList = false;
    }
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      closeList();
      continue;
    }
    const bulletMatch = trimmed.match(/^(?:[-*•]|\d+\.)\s+(.+)$/);
    if (bulletMatch && bulletMatch[1]) {
      if (!inList) {
        out.push("<ul>");
        inList = true;
      }
      out.push(`<li>${formatInlineMarkdown(escapeHtml(bulletMatch[1]))}</li>`);
      continue;
    }
    closeList();
    out.push(`<p>${formatInlineMarkdown(escapeHtml(trimmed))}</p>`);
  }
  closeList();
  return out.join("");
}

function createSameOriginG3markLoader() {
  return async () => ({
    render: async (markdown: string) => renderCompanionMarkdownHtml(markdown),
  });
}

export function ensureSameOriginG3markWrapper(): void {
  if (typeof window === "undefined") return;
  window.loadG3markFullWrapper = createSameOriginG3markLoader();
}

/**
 * Patch the Angular DI token for `loadG3markFullWrapper` on mounted
 * `<agent-assist-companion-agent>` instances (`el.dw.records`) so the custom
 * element uses our same-origin renderer instead of the cross-origin gstatic
 * Web Worker, and apply accessible labels to icon-only reactive header buttons.
 */
export function patchCompanionMarkdownInjector(root: HTMLElement | null): void {
  if (typeof window === "undefined") return;
  ensureSameOriginG3markWrapper();
  const wrapperLoader = window.loadG3markFullWrapper;
  if (!wrapperLoader) return;

  const elements = root
    ? Array.from(root.querySelectorAll("agent-assist-companion-agent"))
    : Array.from(document.querySelectorAll("agent-assist-companion-agent"));

  for (const el of elements) {
    const hostRecord = el as unknown as Record<string, unknown>;
    const dw = isRecord(hostRecord.dw) ? hostRecord.dw : undefined;
    const records = dw?.records;
    if (records instanceof Map) {
      for (const [token, entry] of records.entries()) {
        const tokenStr = String(token);
        if (
          isRecord(entry) &&
          (tokenStr.includes("loadG3markFullWrapper") ||
            (typeof entry.value === "function" &&
              String(entry.value).includes("g3mark_worker")))
        ) {
          entry.value = wrapperLoader;
        }
      }
    }

    try {
      let zType: Record<string, unknown> | null = null;
      if (dw) {
        for (const key of Object.keys(dw)) {
          const val = dw[key];
          if (isRecord(val) && isRecord(val.ra)) zType = val;
          if (isRecord(val) && isRecord(val.componentType) && isRecord(val.componentType.ra)) {
            zType = val.componentType;
          }
          if (isRecord(val) && isRecord(val.instance)) {
            const ctor = (val.instance as { constructor?: unknown }).constructor;
            if ((typeof ctor === "function" || isRecord(ctor)) && isRecord((ctor as Record<string, unknown>).ra)) {
              zType = ctor as Record<string, unknown>;
            }
          }
        }
      }
      if (!zType && Array.isArray(hostRecord.__ngContext__)) {
        for (const item of hostRecord.__ngContext__) {
          if (isRecord(item)) {
            const ctor = (item as { constructor?: unknown }).constructor;
            if ((typeof ctor === "function" || isRecord(ctor)) && isRecord((ctor as Record<string, unknown>).ra)) {
              zType = ctor as Record<string, unknown>;
              break;
            }
          }
        }
      }
      if (zType && isRecord(zType.ra)) {
        const rawDeps = zType.ra.dependencies;
        const deps = typeof rawDeps === "function" ? (rawDeps as () => unknown)() : rawDeps;
        const yMod = Array.isArray(deps)
          ? deps.find(
              (dep): dep is { xb: { Wa: unknown[] } } =>
                isRecord(dep) && isRecord(dep.xb) && Array.isArray(dep.xb.Wa),
            )
          : undefined;
        if (yMod) {
          const fToken = yMod.xb.Wa[0];
          const wProvider = yMod.xb.Wa[1];
          if (isRecord(wProvider) && typeof wProvider.Pa === "function") {
            const wToken = wProvider.U;
            const workingFactory = wProvider.Pa;
            if (isRecord(wToken)) {
              for (const key of Object.keys(wToken)) {
                const slot = wToken[key];
                if (isRecord(slot) && typeof slot.C === "function") {
                  slot.C = () => workingFactory;
                }
              }
            }
            const injector = hostRecord.L;
            if (isRecord(injector) && typeof injector.get === "function" && fToken) {
              const fInst = (injector.get as (token: unknown) => unknown)(fToken);
              if (isRecord(fInst)) {
                fInst.sfa = workingFactory;
              }
            }
          }
        }
      }
    } catch {
      // Ignore Angular internal reflection failures across bundle versions.
    }

    const headerButtons = Array.from(
      el.querySelectorAll<HTMLButtonElement>(".reactive-header button"),
    );
    if (headerButtons[0] && !headerButtons[0].getAttribute("aria-label")) {
      headerButtons[0].setAttribute("aria-label", "Your assistant");
    }
    if (
      headerButtons.length >= 3 &&
      headerButtons[1] &&
      !headerButtons[1].getAttribute("aria-label")
    ) {
      headerButtons[1].setAttribute("aria-label", "Summary");
    }
  }
}
