// Typed on the kit's smart-reply shape (migration M2).
import type { SmartReplyPayload } from "@gecx/companion-kit/replay";

import { Button } from "@/baseline/components/ui/button";

export function SmartReplies({
  replies,
  onUse,
}: {
  replies: SmartReplyPayload["replies"];
  /** Receives the whole reply so hosts can report adoption by replyId. */
  onUse?: (reply: SmartReplyPayload["replies"][number]) => void;
}) {
  if (replies.length === 0) {
    return null;
  }
  return (
    <div>
      <p className="mb-1.5 text-overline font-medium tracking-wide text-muted-foreground uppercase">
        Suggested replies
      </p>
      <div className="flex flex-wrap gap-2">
      {replies.map((reply) => (
        <Button
          key={reply.replyId}
          type="button"
          variant="outline"
          size="sm"
          className="h-auto whitespace-normal rounded-full text-left"
          disabled={!onUse}
          title={onUse ? undefined : "Smart-reply adoption is not available in this runtime."}
          onClick={onUse ? () => onUse(reply) : undefined}
        >
          <span>{reply.text}</span>
          {reply.confidence != null ? <span className="text-xs text-muted-foreground">Confidence {reply.confidence.toFixed(2)}</span> : null}
        </Button>
      ))}
      </div>
    </div>
  );
}
