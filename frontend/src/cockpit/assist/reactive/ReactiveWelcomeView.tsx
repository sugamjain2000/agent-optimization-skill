import { ListChecks, MessageCircleQuestion, Search } from "lucide-react";
import type { ComponentType } from "react";


const QUICK_ACTIONS: Array<{
  Icon: ComponentType<{ className?: string }>;
  title: string;
  subtitle: string;
}> = [
  {
    Icon: MessageCircleQuestion,
    title: "Ask about the conversation",
    subtitle: "Use the live human transcript",
  },
  {
    Icon: Search,
    title: "Search the knowledge base",
    subtitle: "Find grounded answers and source material",
  },
  {
    Icon: ListChecks,
    title: "Find a tool or workflow",
    subtitle: "Get the next recommended step",
  },
];

interface ReactiveWelcomeViewProps {
  title?: string | undefined;
  description?: string | undefined;
  examplePrompts: readonly string[];
  onAsk?: (question: string) => void;
}

export function ReactiveWelcomeView({ examplePrompts, onAsk, title = "How can I help you today?", description }: ReactiveWelcomeViewProps) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-2 text-center">
      {/* Carries the stock welcome hook class so theme flash (gradient
          heading) lands on this custom slot too. */}
      <h2 className="aui-thread-welcome-message-inner text-lg font-semibold">
        {title}
      </h2>
      {description ? <p className="text-xs text-muted-foreground">{description}</p> : null}
      <div role="list" aria-label="Companion capabilities" className="flex w-full max-w-96 flex-col gap-1">
        {QUICK_ACTIONS.map(({ Icon, title, subtitle }, index) => {
          // Before the package loads, fall back to the heading itself
          // rather than sending nothing.
          const promptText = examplePrompts[index] ?? title;
          return (
            <button
              key={title}
              type="button"
              disabled={!onAsk}
              onClick={() => onAsk?.(promptText)}
              className="flex items-center gap-3 rounded-xl border bg-card px-3 py-2 text-left hover:bg-muted"
            >
              <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
                <Icon className="size-4" />
              </span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{title}</span>
                <span className="hidden truncate text-xs text-muted-foreground @lg:block">{subtitle}</span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
