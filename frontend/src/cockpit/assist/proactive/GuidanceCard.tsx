// One pushed guidance card. The generated answer is the primary content;
// sources are a compact provenance footer. Long content clamps to the
// card height budget with an explicit expand — never a warning line (the
// normalizer decides how much arrives; the card decides how much shows).
// Typed on the kit's GuidanceItem (migration M2).
import type {
  GuidanceItem,
  SuggestionFeedbackRating,
  SuggestionFeedbackReason,
  ToolExecutionState,
} from "@gecx/companion-kit/replay";
import { Database, SendHorizontal, Sparkles, Wrench } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { Button } from "@/baseline/components/ui/button";
import { cn } from "@/baseline/lib/utils";

import { FeedbackControl } from "./FeedbackControl";

interface KnowledgeBadge {
  code: string;
  kind: "kb" | "sop";
  cleanTitle: string;
}

const LEADING_BADGE_RE = /^\s*(?:\[\s*((?:KB|SOP)-[A-Za-z0-9_-]+)\s*\]|((?:KB|SOP)-[A-Za-z0-9_-]+))(?:\s*[:—–-]\s*|\s+)(.*)$/i;
const INLINE_BADGE_RE = /\b((?:KB|SOP)-[A-Za-z0-9_-]+)\b/i;

export function extractKnowledgeBadge(title: string, uri?: string | null): KnowledgeBadge | null {
  const leading = title.match(LEADING_BADGE_RE);
  if (leading) {
    const rawCode = (leading[1] ?? leading[2] ?? "").toUpperCase();
    const kind = rawCode.startsWith("SOP-") ? "sop" : "kb";
    const remainder = (leading[3] ?? "").trim();
    return {
      code: rawCode,
      kind,
      cleanTitle: remainder || title.trim(),
    };
  }

  const inline = title.match(INLINE_BADGE_RE) ?? uri?.match(INLINE_BADGE_RE);
  if (inline?.[1]) {
    const rawCode = inline[1].toUpperCase();
    return {
      code: rawCode,
      kind: rawCode.startsWith("SOP-") ? "sop" : "kb",
      cleanTitle: title.trim(),
    };
  }

  return null;
}

export function KnowledgeBadgePill({
  badge,
  className,
}: {
  badge: Pick<KnowledgeBadge, "code" | "kind">;
  className?: string | undefined;
}) {
  return (
    <span
      data-knowledge-badge={badge.code}
      className={cn(
        "inline-flex shrink-0 items-center rounded-sm border px-1.5 py-0.5 font-mono text-overline font-semibold",
        badge.kind === "sop"
          ? "border-primary/35 bg-primary/10 text-primary"
          : "border-border bg-secondary text-secondary-foreground",
        className,
      )}
    >
      {badge.code}
    </span>
  );
}

// Collapsed height budget: ~14rem keeps three cards visible in the rail
// on an 11-inch (1366x768) screen. See the cockpit spec's sizing budget.
const COLLAPSED_MAX_CLASS = "max-h-56";

const TOOL_STATE_LABEL: Record<ToolExecutionState, string> = {
  TRIGGERED: "Running",
  RUNNING: "Running",
  NEEDS_CONFIRMATION: "Needs confirmation",
  COMPLETED: "Completed",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
};

export function GuidanceCard({
  guidance,
  onUseReply,
  onFeedback,
  onComment,
  updateCount = 1,
  presentation = false,
  embedded = false,
  headerActions,
  children,
}: {
  guidance: GuidanceItem;
  presentation?: boolean | undefined;
  embedded?: boolean | undefined;
  headerActions?: ReactNode | undefined;
  children?: ReactNode | undefined;
  onUseReply?: ((reply: string) => void) | undefined;
  onFeedback?: ((rating: SuggestionFeedbackRating, reasonCode?: SuggestionFeedbackReason) => void) | undefined;
  onComment?: ((editedText: string) => void) | undefined;
  /** How many re-fired copies of this title (REQ-B6b-f) folded into this
   * card. 1 (the default) renders no marker. */
  updateCount?: number | undefined;
}) {
  const source = guidance.instructionSource;
  const actions = source?.actions ?? [];
  const knowledgeSources = guidance.knowledgeSources ?? [];
  const suggestedQuestions = guidance.suggestedQuestions ?? [];
  const toolExecutions = guidance.toolExecutions ?? [];
  const titleBadge = extractKnowledgeBadge(guidance.title);
  const renderedTitle = titleBadge ? titleBadge.cleanTitle : guidance.title;
  const sourceBadges = knowledgeSources
    .map((entry) => extractKnowledgeBadge(entry.title, entry.uri))
    .filter((entry): entry is NonNullable<typeof entry> => entry !== null);

  const bodyRef = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [overflowing, setOverflowing] = useState(false);
  useLayoutEffect(() => {
    if (!expanded && bodyRef.current) {
      setOverflowing(bodyRef.current.scrollHeight > bodyRef.current.clientHeight + 1);
    }
  }, [expanded, guidance]);
  const showToggle = overflowing || expanded;
  const Container = embedded ? "section" : "article";

  return (
    <Container className={embedded ? "text-card-foreground" : "rounded-lg border bg-card p-3 text-card-foreground shadow-(--elevation-raised)"}>
      <div
        ref={bodyRef}
        className={cn("relative", !presentation && !expanded && cn(COLLAPSED_MAX_CLASS, "overflow-hidden"))}
      >
        <div hidden={embedded} className={cn("flex items-center gap-2", presentation && "-mx-3 -mt-3 mb-4 border-b bg-muted/30 px-4 py-3")}>
          {presentation ? <Sparkles aria-hidden="true" className="size-5 shrink-0 text-primary" /> : null}
          {titleBadge ? <KnowledgeBadgePill badge={titleBadge} /> : null}
          <h3 className="text-sm font-semibold">{renderedTitle}</h3>
          {headerActions ? <div className="ml-auto flex shrink-0 items-center gap-1">{headerActions}</div> : null}
          {updateCount > 1 ? (
            <span
              className="rounded-full bg-secondary px-1.5 py-0.5 text-overline font-medium text-secondary-foreground"
              title={`The provider re-emitted this card ${updateCount} times; showing the latest`}
            >
              updated ×{updateCount}
            </span>
          ) : null}
        </div>
        {!presentation && source?.condition ? (
          <p className="mt-1 text-xs text-muted-foreground">{source.condition}</p>
        ) : null}

        {guidance.suggestedAction ? (
          <p className={cn("text-sm leading-relaxed", presentation ? "px-1" : "mt-2")}>{guidance.suggestedAction.guideline}</p>
        ) : null}

        {!presentation && actions.length > 0 ? (
          <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-sm">
            {actions.map((action, index) => (
              <li key={index}>{action}</li>
            ))}
          </ol>
        ) : null}

        {guidance.suggestedReply ? (
          <div className="mt-2 flex items-start gap-1 rounded-md bg-secondary/40 p-2">
            <blockquote className="min-w-0 flex-1 border-l-2 border-primary pl-3 text-sm italic">
              {guidance.suggestedReply.text}
            </blockquote>
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="size-7 shrink-0 rounded-full"
              aria-label="Use suggested reply"
              disabled={!onUseReply}
              onClick={
                onUseReply && guidance.suggestedReply
                  ? () => onUseReply(guidance.suggestedReply!.text)
                  : undefined
              }
            >
              <SendHorizontal className="size-3.5" />
            </Button>
          </div>
        ) : null}

        {presentation && children ? <div className="mt-4 space-y-3">{children}</div> : null}

        {presentation && knowledgeSources.length > 0 ? (
          <details data-presentation-expand="sources" className="mt-4 border-t pt-3">
            <summary className="flex cursor-pointer flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
              <Database aria-hidden="true" className="size-3.5 shrink-0" />
              {sourceBadges.map((badge) => (
                <KnowledgeBadgePill key={badge.code} badge={badge} />
              ))}
              <span>
                {knowledgeSources
                  .map((entry) => extractKnowledgeBadge(entry.title, entry.uri)?.cleanTitle ?? entry.title)
                  .join(" · ")}
              </span>
            </summary>
            <div className="mt-2 space-y-2 text-xs text-muted-foreground">
              {knowledgeSources.map((entry, index) => {
                const badge = extractKnowledgeBadge(entry.title, entry.uri);
                const label = badge ? badge.cleanTitle : entry.title;
                return (
                  <div key={index} className="space-y-0.5">
                    {entry.uri ? (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {badge ? <KnowledgeBadgePill badge={badge} /> : null}
                        <a href={entry.uri} target="_blank" rel="noreferrer" className="text-primary underline">
                          {label}
                        </a>
                      </div>
                    ) : null}
                    {entry.snippets?.map((snippet, i) => <p key={i}>{snippet}</p>)}
                  </div>
                );
              })}
            </div>
          </details>
        ) : null}

        {!presentation && knowledgeSources.length > 0 ? (
          // Answer-first, sources as a compact strip beneath (design decision
          // 2026-08-27: the generated text is the content; sources are a
          // small provenance footer).
          <section className="mt-2 border-t pt-2">
            <ul className="space-y-1">
              {knowledgeSources.map((entry, index) => {
                const badge = extractKnowledgeBadge(entry.title, entry.uri);
                const label = badge ? badge.cleanTitle : entry.title;
                return (
                  <li key={index} className="flex flex-wrap items-center gap-1.5 text-xs">
                    <Database className="size-3 shrink-0 text-muted-foreground" />
                    {badge ? <KnowledgeBadgePill badge={badge} /> : null}
                    {entry.uri ? (
                      <a
                        href={entry.uri}
                        target="_blank"
                        rel="noreferrer"
                        className="text-primary underline underline-offset-2"
                      >
                        {label}
                      </a>
                    ) : (
                      <span>{label}</span>
                    )}
                    {entry.snippets?.map((snippet, snippetIndex) => (
                      <p key={snippetIndex} className="w-full text-muted-foreground">{snippet}</p>
                    ))}
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        {!presentation && suggestedQuestions.length > 0 ? (
          <ul className="mt-2 space-y-0.5 text-xs text-muted-foreground">
            {suggestedQuestions.map((entry) => (
              <li key={entry.query}>
                <span className="font-medium text-foreground">{entry.query}</span>
                {entry.answer ? <span> — {entry.answer}</span> : null}
              </li>
            ))}
          </ul>
        ) : null}

        {!presentation && toolExecutions.length > 0 ? (
          <ul className="mt-2 space-y-1">
            {toolExecutions.map((execution) => (
              <li
                key={execution.executionId}
                className="flex items-center gap-2 rounded-md bg-muted px-2 py-1 text-xs"
              >
                <Wrench className="size-3 shrink-0 text-muted-foreground" />
                <span className="font-medium">{execution.displayName}</span>
                <span
                  className={cn(
                    "ml-auto",
                    execution.state === "FAILED" ? "text-destructive" : "text-muted-foreground",
                  )}
                >
                  {TOOL_STATE_LABEL[execution.state]}
                </span>
              </li>
            ))}
          </ul>
        ) : null}

        {!presentation && !expanded && overflowing ? (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-card to-transparent" />
        ) : null}
      </div>
      {(!presentation && showToggle) || onFeedback || onComment ? (
        <div className="mt-1 flex items-center justify-between">
          {showToggle ? (
            <button
              type="button"
              onClick={() => setExpanded((value) => !value)}
              className="text-xs font-medium text-primary"
            >
              {expanded ? "Show less" : "Show more"}
            </button>
          ) : (
            <span />
          )}
          <FeedbackControl onFeedback={onFeedback} onComment={onComment} />
        </div>
      ) : null}
    </Container>
  );
}
