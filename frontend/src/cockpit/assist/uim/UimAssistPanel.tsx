import { useUimHost } from "@gecx/companion-kit/react";
import { useEffect, useMemo } from "react";
import { setConsoleTheme, useConsoleTheme } from "../../chrome/ConsoleTheme";
import {
  ensureSameOriginG3markWrapper,
  patchCompanionMarkdownInjector,
} from "../companionUi";

interface UimAssistPanelProps {
  /** Full provider conversation resource name from the call's binding. */
  conversationName?: string | undefined;
  /** Reserved placeholder conversation; the module shows it while unbound. */
  standbyConversationName?: string | undefined;
  conversationProfileName?: string | undefined;
  /** Session-bound socket token minted by POST /api/v1/uim/notifier-token. */
  notifierToken?: string | undefined;
  /** Cockpit ownership alone gates interaction; call state does not. */
  interactive?: boolean | undefined;
  /** Presentation channel on <agent-assist-companion-agent>. */
  channel?: "chat" | "voice" | undefined;
  /** Invoked when the operator clicks Copy/Use on a suggested reply or workflow message inside UIM. */
  onSuggestedMessageSelected?: ((message: string) => void) | undefined;
  /** Answer record key when a pre-generated summary is ready to display. */
  replaySummaryId?: string | undefined;
  /** Start "Your assistant" collapsed so proactive guidance gets full height. */
  assistantCollapsed?: boolean | undefined;
}

/** Application chrome only. The connector owns Google's element, its data
 * path through the gateway proxy, and its Socket.IO subscription. */
export function UimAssistPanel({
  conversationName,
  standbyConversationName,
  conversationProfileName,
  notifierToken,
  interactive = true,
  channel = "voice",
  onSuggestedMessageSelected,
  replaySummaryId,
  assistantCollapsed,
}: UimAssistPanelProps) {
  ensureSameOriginG3markWrapper();
  const { theme } = useConsoleTheme();
  const summaryRequest = useMemo(
    () => (replaySummaryId ? { key: replaySummaryId } : undefined),
    [replaySummaryId],
  );
  const { ref, status, error, themeError } = useUimHost({
    conversationName,
    standbyConversationName,
    conversationProfileName,
    notifierToken,
    theme,
    onThemeChange: setConsoleTheme,
    interactive,
    channel,
    onSuggestedMessageSelected,
    summaryRequest,
    assistantCollapsed,
    background: "var(--muted)",
  });

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    patchCompanionMarkdownInjector(root);
    const observer = new MutationObserver(() => {
      patchCompanionMarkdownInjector(root);
    });
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [ref, status]);

  return (
    <section className="relative h-full min-h-0 min-w-0" data-testid="uim-assist-panel">
      <div ref={ref} className="h-full min-h-0 min-w-0" data-uim-status={status} />
      {error ? (
        <p
          role="alert"
          className="absolute inset-x-3 top-3 z-10 rounded-lg border border-destructive/30 bg-card p-3 text-sm text-destructive"
        >
          {error}
        </p>
      ) : null}
      {themeError && !error ? (
        <p role="status" className="absolute inset-x-3 top-3 z-10 rounded-lg border bg-card p-3 text-sm">
          {themeError}
        </p>
      ) : null}
      {status === "loading" ? (
        <p role="status" className="absolute inset-x-3 top-3 p-3 text-sm">
          Loading Agent Assist…
        </p>
      ) : null}
    </section>
  );
}
