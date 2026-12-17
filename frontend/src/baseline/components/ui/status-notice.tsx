import type { ComponentProps, ReactNode } from "react";
import { CircleAlert, CircleCheck, Info, LoaderCircle } from "lucide-react";

import { cn } from "@/baseline/lib/utils";

const tones = {
  success: "border-success/50 bg-success/10 text-foreground",
  warning: "border-warning/50 bg-warning/10 text-foreground",
  error: "border-destructive/50 bg-destructive/10 text-destructive",
  info: "border-border bg-muted text-muted-foreground",
};

const toneIcons = {
  success: CircleCheck,
  warning: CircleAlert,
  error: CircleAlert,
  info: Info,
};

export type StatusNoticeTone = keyof typeof tones;

export interface StatusNoticeProps extends Omit<ComponentProps<"div">, "title" | "role"> {
  tone?: StatusNoticeTone | undefined;
  title: string;
  children?: ReactNode | undefined;
  busy?: boolean | undefined;
  className?: string | undefined;
}

/** Shared status contract: readable label, semantic pair, and accessible live region. */
export function StatusNotice({ tone = "info", title, children, busy = false, className, ...props }: StatusNoticeProps) {
  const Icon = busy ? LoaderCircle : toneIcons[tone];
  return <div role={tone === "error" ? "alert" : "status"} aria-live={tone === "error" ? "assertive" : "polite"}
    className={cn("flex min-w-0 items-start gap-3 rounded-lg border px-4 py-3 text-sm", tones[tone], className)} {...props}>
    <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", busy && "animate-spin motion-reduce:animate-none")} />
    <div className="min-w-0"><p className="font-semibold">{title}</p>{children ? <div className="mt-1 break-words">{children}</div> : null}</div>
  </div>;
}
