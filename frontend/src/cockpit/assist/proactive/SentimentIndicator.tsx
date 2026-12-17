// Compact sentiment: icon + score only — the tint and number carry the
// meaning (design decision 2026-08-27; no text labels). Typed on the
// kit's SentimentPayload (migration M2).
import type { SentimentPayload } from "@gecx/companion-kit/replay";
import { Frown, Meh, Smile } from "lucide-react";

import { cn } from "@/baseline/lib/utils";

const TONE: Record<SentimentPayload["sentiment"], { Icon: typeof Smile; className: string }> = {
  NEGATIVE: { Icon: Frown, className: "bg-destructive/10 text-destructive" },
  NEUTRAL: { Icon: Meh, className: "bg-muted text-muted-foreground" },
  POSITIVE: { Icon: Smile, className: "bg-success/10 text-success" },
};

export function SentimentIndicator({ sentiment }: { sentiment: SentimentPayload }) {
  const { Icon, className } = TONE[sentiment.sentiment];
  return (
    <span
      aria-label={`Caller sentiment: ${sentiment.sentiment.toLowerCase()} ${sentiment.score.toFixed(1)}`}
      className={cn(
        "inline-flex w-fit items-center gap-1.5 rounded-full px-2 py-1 text-xs font-medium",
        className,
      )}
    >
      <Icon className="size-3.5" />
      {sentiment.score.toFixed(1)}
    </span>
  );
}
