import type { AppliedAction, PresentationSurfaceState } from "@/hosts/replay/presentation/types";

/** Restore inspection state from authored cues, never from previous DOM state. */
export function foldPresentationActions(actions: readonly AppliedAction[]): PresentationSurfaceState {
  const state: PresentationSurfaceState = { tab: "proactive", moduleView: "assistant", expanded: [] };
  const expanded = new Set<PresentationSurfaceState["expanded"][number]>();
  for (const { id, action, retained } of actions) {
    if (action.kind === "tab") { state.tab = action.target; state.moduleView = "assistant"; state.scroll = undefined; expanded.delete("tool"); }
    else if (action.kind === "expand") {
      state.scroll = undefined;
      if (action.target !== "tool") expanded.delete("tool");
      expanded.add(action.target);
      state.moduleView = action.target === "tool" ? "tools" : action.target === "workflow" ? "workflow" : "assistant";
      if (action.target !== "sources") state.tab = "proactive";
    } else if (action.kind === "approve") {
      state.moduleView = "assistant";
      state.tab = "proactive";
      state.scroll = undefined;
      expanded.delete("tool");
    } else if (action.kind === "create-summary") {
      state.tab = "summary";
      state.moduleView = "assistant";
      state.summaryRequested = true;
      state.scroll = undefined;
    } else if (action.kind === "scroll" && action.target === "assist") state.scroll = action.position;
    state.action = retained ? undefined : { ...action, id };
  }
  state.expanded = [...expanded];
  return state;
}

const markerTimers = new WeakMap<HTMLElement, number>();

/** Bounded, visible effect on the actual inspected control. No provider action. */
export function indicateScriptedInteraction(element: HTMLElement): void {
  clearTimeout(markerTimers.get(element));
  element.dataset.replayInteraction = "active";
  element.classList.add("ring-2", "ring-primary", "ring-inset");
  markerTimers.set(element, window.setTimeout(() => {
    element.removeAttribute("data-replay-interaction");
    element.classList.remove("ring-2", "ring-primary", "ring-inset");
    markerTimers.delete(element);
  }, 700));
}
