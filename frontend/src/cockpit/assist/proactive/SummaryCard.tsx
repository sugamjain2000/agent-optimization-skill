// Typed on the kit's summary sections (kit state stores the sections
// record; order is the record's insertion order — the normalizer owns
// it). Renders document-style to match the assistant view (nit review
// 2026-08-28): chip headers per section, flowing text, no card box —
// the summary lives on the same surface the chat does.
import type { SummarySectionPayload } from "@gecx/companion-kit/replay";

export function SummaryCard({ sections }: { sections: SummarySectionPayload["sections"] }) {
  return (
    <dl className="space-y-3">
      {Object.entries(sections).map(([section, text]) => (
        <div key={section}>
          <dt>
            <span className="inline-flex rounded-full bg-secondary px-2 py-0.5 text-overline font-medium tracking-wide text-secondary-foreground uppercase">
              {section.replace(/_/g, " ")}
            </span>
          </dt>
          <dd className="mt-1 text-sm leading-relaxed">{text}</dd>
        </div>
      ))}
    </dl>
  );
}
