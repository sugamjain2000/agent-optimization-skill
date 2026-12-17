// Wrapper for a human/human transcript thread: both speakers render
// encapsulated. The theme's brand rail is a virtual-agent signifier, so
// the gecx-human-thread marker opts out of it, and caller turns get the
// same structural bubble the stock user side has — left-aligned, fit to
// content. Brand tinting of either bubble stays with the design system.
import { cn } from "@/baseline/lib/utils";

const CALLER_BUBBLE_CLASSES = [
  "[&_.aui-assistant-message-content]:bg-muted",
  "[&_.aui-assistant-message-content]:w-fit",
  "[&_.aui-assistant-message-content]:max-w-[85%]",
  "[&_.aui-assistant-message-content]:rounded-xl",
  "[&_.aui-assistant-message-content]:px-4",
  "[&_.aui-assistant-message-content]:py-2",
].join(" ");

export function HumanThread({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("gecx-human-thread", CALLER_BUBBLE_CLASSES, className)}>{children}</div>
  );
}
