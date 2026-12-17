// Typed on the kit's citation part shape (migration M2).
import type { ReactiveMessagePartCitation } from "@gecx/companion-kit/replay";
import { Database } from "lucide-react";

import { extractKnowledgeBadge, KnowledgeBadgePill } from "./GuidanceCard";

export function CitationSources({ citations }: { citations: ReactiveMessagePartCitation[] }) {
  return (
    <section className="rounded-lg border bg-card p-3 text-card-foreground">
      <h4 className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        <Database className="size-3" />
        Citations
      </h4>
      <ul className="mt-1 space-y-1.5 text-sm">
        {citations.map((citation, index) => {
          const badge = extractKnowledgeBadge(citation.title, citation.uri);
          const displayTitle = badge ? badge.cleanTitle : citation.title;
          return (
            <li key={index} className="space-y-0.5">
              <div className="flex flex-wrap items-center gap-1.5">
                {badge ? <KnowledgeBadgePill badge={badge} /> : null}
                {citation.uri ? (
                  <a
                    href={citation.uri}
                    target="_blank"
                    rel="noreferrer"
                    className="text-primary underline underline-offset-2"
                  >
                    {displayTitle}
                  </a>
                ) : (
                  <span>{displayTitle}</span>
                )}
              </div>
              {citation.snippet ? (
                <p className="text-xs text-muted-foreground">{citation.snippet}</p>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
