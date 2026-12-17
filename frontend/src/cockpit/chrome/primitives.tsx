// Portal chrome primitives, extracted from the 2026-08-28 mockup review.
// Structure lives here; every color/radius/shadow is a theme token — the
// design system stays the only styling door. Four shapes:
//   PanelHeader — overline + title (+ status dot / right-side chip), with
//     a tinted variant for the transcript band (accent token).
//   StatusChip  — small bordered pill (lifecycle stage, pause state).
//   StatBox     — bordered label/value tile (event counts, stream stats).
//   EmptyState  — icon circle (secondary tint) + title + muted subtitle,
//     the one empty pattern every region uses.
import type { ComponentType, ReactNode } from "react";

import { cn } from "@/baseline/lib/utils";

/** The panel-card treatment every cockpit region shares: a rounded card
 * surface with raised elevation, floating on the muted canvas. */
export const panelClass =
  "min-h-0 overflow-hidden rounded-xl border bg-card shadow-(--elevation-raised)";

export function PanelHeader({
  overline,
  title,
  dot = false,
  right,
}: {
  overline?: string;
  title: string;
  dot?: boolean;
  right?: ReactNode;
}) {
  // Fixed height so every panel's header aligns across the cockpit,
  // and ONE shade for every bento header — the card surface (decided
  // 2026-08-28: three header shades collapsed to one, white won).
  return (
    <header className="flex h-12 items-center gap-2 border-b bg-card px-3">
      {dot ? <span className="size-2 shrink-0 rounded-full bg-foreground/70" /> : null}
      <div className="min-w-0">
        {overline ? (
          <p className="text-overline leading-tight font-medium tracking-wide text-muted-foreground uppercase">
            {overline}
          </p>
        ) : null}
        <h2 className="truncate text-sm leading-tight font-semibold">{title}</h2>
      </div>
      {right ? <span className="ml-auto shrink-0">{right}</span> : null}
    </header>
  );
}

export function StatusChip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border bg-card px-2.5 py-0.5 text-xs font-medium capitalize text-card-foreground">
      {children}
    </span>
  );
}

export function StatBox({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="min-w-0 flex-1 rounded-lg border bg-muted/40 px-2.5 py-1.5">
      <p className="text-overline font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </p>
      <p className="truncate text-sm font-semibold">{value}</p>
    </div>
  );
}

/**
 * Compact key:value facts on a grey inset (nit review 2026-08-28):
 * keys and values sit adjacent in an auto/1fr grid so each pair reads
 * as one line — never justified to opposite card edges.
 */
export function InsetKeyValues({ entries }: { entries: Record<string, string> }) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-md bg-muted px-2.5 py-2 text-xs">
      {Object.entries(entries).map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-muted-foreground">{key}</dt>
          <dd className="truncate font-mono">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function EmptyState({
  Icon,
  title,
  subtitle,
  className,
}: {
  Icon: ComponentType<{ className?: string }>;
  title: string;
  subtitle?: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-2.5 p-6 text-center",
        className,
      )}
    >
      <span className="flex size-12 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
        <Icon className="size-5" />
      </span>
      <p className="text-sm font-semibold">{title}</p>
      {subtitle ? <p className="max-w-72 text-xs text-muted-foreground">{subtitle}</p> : null}
    </div>
  );
}
