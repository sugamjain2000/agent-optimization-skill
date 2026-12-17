import { describe, expect, it } from "vitest";
import { foldPresentationActions } from "./presentation-actions";

describe("authored presentation inspection", () => {
  it("restores solely from the chosen prefix and keeps transcript scroll separate", () => {
    const actions = [
      { id: "a", action: { kind: "expand", target: "guidance" } },
      { id: "b", action: { kind: "tab", target: "reactive" } },
      { id: "c", action: { kind: "scroll", target: "assist", position: "bottom" } },
      { id: "d", action: { kind: "scroll", target: "transcript", position: "top" } },
    ] as const;
    expect(foldPresentationActions(actions)).toMatchObject({ tab: "reactive", expanded: ["guidance"], scroll: "bottom" });
    expect(foldPresentationActions(actions.slice(0, 1))).toMatchObject({ tab: "proactive", expanded: ["guidance"] });
    expect(foldPresentationActions([...actions, { id: "summary", action: { kind: "tab", target: "summary" } }]).scroll).toBeUndefined();
    expect(foldPresentationActions([])).toEqual({ tab: "proactive", moduleView: "assistant", expanded: [] });
  });
});


describe("Google's exclusive view", () => {
  it("returns from retained workflow and tool disclosures to approval, and restores on rewind", () => {
    const actions = [
      { id: "workflow", action: { kind: "expand", target: "workflow" } },
      { id: "tools", action: { kind: "expand", target: "tool" } },
      { id: "approval", action: { kind: "approve", executionId: "fee" } },
    ] as const;
    expect(foldPresentationActions(actions.slice(0, 1))).toMatchObject({ moduleView: "workflow", expanded: ["workflow"] });
    expect(foldPresentationActions(actions.slice(0, 2))).toMatchObject({ moduleView: "tools", expanded: ["workflow", "tool"] });
    expect(foldPresentationActions(actions)).toMatchObject({ moduleView: "assistant", tab: "proactive", expanded: ["workflow"] });
    expect(foldPresentationActions(actions.slice(0, 1))).toMatchObject({ moduleView: "workflow" });
  });
});
