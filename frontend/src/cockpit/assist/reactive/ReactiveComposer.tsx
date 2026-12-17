// Text-only private Ask composer; conversation audio belongs to the host.
import { ReactiveComposerView } from "./ReactiveComposerView";

export function ReactiveComposer({ readOnly = false }: { readOnly?: boolean | undefined; autoFocus?: boolean | undefined }) {
  return <ReactiveComposerView readOnly={readOnly} />;
}
