import { Select } from "@/baseline/components/ui/select";
import type { AssistRenderer } from "./view-settings";

export function AssistViewSelector({ renderer, onChange }: {
  renderer: AssistRenderer;
  onChange?: ((renderer: AssistRenderer) => void) | undefined;
}) {
  if (!onChange) return null;
  return <label className="flex items-center gap-2 text-xs">Assist view
    <Select aria-label="Assist view" value={renderer} onChange={event => onChange(event.target.value as AssistRenderer)} className="h-auto px-2 py-1">
      <option value="react">Custom UI</option>
      <option value="uim">Google UI modules</option>
    </Select>
  </label>;
}
