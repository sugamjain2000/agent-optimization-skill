// Compact per-suggestion rating (the pilot's proven pattern): a quiet
// thumbs pair plus a note button in the card footer; thumbs-down expands
// to the two reason chips, the note opens a freeform-text dialog. Speaks
// the kit's feedback vocabulary (migration M2): UI labels stay friendly,
// the mapping to rating/reasonCode/editedText lives here and nowhere
// else.
import type { SuggestionFeedbackRating, SuggestionFeedbackReason } from "@gecx/companion-kit/replay";
import { NotebookPen, ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";

import { Button } from "@/baseline/components/ui/button";
import { Textarea } from "@/baseline/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/baseline/components/ui/dialog";
import { cn } from "@/baseline/lib/utils";

// Friendly chip label → kit reason code. The vocabulary is the kit's;
// the words are ours.
const DOWN_REASONS = [
  ["Not useful", "IRRELEVANT"],
  ["Inappropriate", "INAPPROPRIATE"],
] as const satisfies ReadonlyArray<readonly [string, SuggestionFeedbackReason]>;

function CommentDialog({ onComment }: { onComment: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");

  const save = () => {
    const trimmed = text.trim();
    if (trimmed) {
      onComment(trimmed);
    }
    setText("");
    setOpen(false);
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <button
          type="button"
          aria-label="Add written feedback"
          className="rounded-full p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <NotebookPen className="size-3.5" />
        </button>
      </DialogTrigger>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Feedback on this suggestion</DialogTitle>
        </DialogHeader>
        <Textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={4}
          autoFocus
          placeholder="What should have been suggested instead?"
          className="resize-none bg-transparent p-2 focus-visible:ring-1"
        />
        <DialogFooter>
          <Button type="button" disabled={!text.trim()} onClick={save}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function FeedbackControl({
  onFeedback,
  onComment,
}: {
  onFeedback?: ((rating: SuggestionFeedbackRating, reasonCode?: SuggestionFeedbackReason) => void) | undefined;
  /** Freeform note; submits as the kit's editedText. */
  onComment?: ((editedText: string) => void) | undefined;
}) {
  const [state, setState] = useState<"idle" | "choosing" | "done">("idle");
  const [given, setGiven] = useState<"up" | "down" | null>(null);

  if (!onFeedback && !onComment) {
    return null;
  }

  if (state === "done") {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        {given === "up" ? (
          <ThumbsUp className="size-3.5 text-success" />
        ) : (
          <ThumbsDown className="size-3.5" />
        )}
        Thanks
      </span>
    );
  }

  if (state === "choosing") {
    return (
      <span className="inline-flex items-center gap-1">
        {DOWN_REASONS.map(([label, reasonCode]) => (
          <button
            key={reasonCode}
            type="button"
            onClick={() => {
              onFeedback?.("UNHELPFUL", reasonCode);
              setGiven("down");
              setState("done");
            }}
            className="rounded-full border px-2 py-0.5 text-xs text-muted-foreground hover:bg-muted"
          >
            {label}
          </button>
        ))}
      </span>
    );
  }

  const iconButton = "rounded-full p-1 text-muted-foreground hover:bg-muted hover:text-foreground";
  return (
    <span className="inline-flex items-center">
      {onFeedback ? (
        <>
          <button
            type="button"
            aria-label="Good suggestion"
            className={cn(iconButton)}
            onClick={() => {
              onFeedback("HELPFUL");
              setGiven("up");
              setState("done");
            }}
          >
            <ThumbsUp className="size-3.5" />
          </button>
          <button
            type="button"
            aria-label="Rate down"
            className={cn(iconButton)}
            onClick={() => setState("choosing")}
          >
            <ThumbsDown className="size-3.5" />
          </button>
        </>
      ) : null}
      {onComment ? <CommentDialog onComment={onComment} /> : null}
    </span>
  );
}
