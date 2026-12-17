import { ComposerPrimitive } from "@assistant-ui/react";
import { SendHorizontal } from "lucide-react";
import { Button } from "@/baseline/components/ui/button";

/** Presentation only; recorded hosts keep the composer read-only. */
export function ReactiveComposerView({ readOnly = false }: {
  readOnly?: boolean | undefined;
}) {
  return <ComposerPrimitive.Root className="flex items-center gap-1 rounded-full border bg-card pl-4 pr-1 shadow-(--elevation-raised) focus-within:shadow-(--elevation-lifted)">
    <ComposerPrimitive.Input rows={1} placeholder="Say something to your assistant" aria-label="Message your Companion" disabled={readOnly}
      className="min-h-10 flex-1 resize-none bg-transparent py-2.5 text-sm outline-none placeholder:text-muted-foreground" />
    <ComposerPrimitive.Send asChild disabled={readOnly || undefined}><Button type="submit" size="icon" aria-label="Send" disabled={readOnly || undefined} className="size-8 shrink-0 rounded-full"><SendHorizontal className="size-4" /></Button></ComposerPrimitive.Send>
  </ComposerPrimitive.Root>;
}
