import { act, renderHook } from "@testing-library/react";
import { HeadlessCompanionClient } from "@gecx/companion-kit";
import { afterEach, expect, test, vi } from "vitest";

import { foldAssist } from "../../state/companionState";
import { foldChrome } from "../../state/conversationState";
import { guidedDemoScript } from "./testFixtures";
import { useGuidedDemo } from "./useGuidedDemo";

afterEach(() => vi.restoreAllMocks());

test("every build replays the canonical prefix, forwards and backwards", () => {
  const { result } = renderHook(() => useGuidedDemo(guidedDemoScript));
  const last = guidedDemoScript.checkpoints.length - 1;
  for (let index = 0; index <= last; index++) {
    expect(result.current.index).toBe(index);
    expect(result.current.error).toBeNull();
    const events = guidedDemoScript.checkpoints.slice(0, index + 1).flatMap(step => step.events);
    expect(result.current.assist).toEqual(foldAssist(events));
    // Replay overlays an active text stage the way the live seat overlays the call record.
    expect(result.current.chrome).toEqual({ ...foldChrome(events), stage: "active_text" });
    act(() => result.current.advance());
  }
  expect(result.current.index).toBe(last);
  for (let index = last; index >= 0; index--) {
    const events = guidedDemoScript.checkpoints.slice(0, index + 1).flatMap(step => step.events);
    expect(result.current.assist).toEqual(foldAssist(events));
    act(() => result.current.back());
  }
  expect(result.current.index).toBe(0);
});

test("a repeated click before a build commits cannot skip it; restart clears later state", () => {
  const { result } = renderHook(() => useGuidedDemo(guidedDemoScript));
  // Two rapid clicks before the first build commits must land on index 1,
  // never skip ahead to index 2.
  act(() => { result.current.advance(); result.current.advance(); });
  expect(result.current.index).toBe(1);
  expect(result.current.assist.guidances).toHaveLength(1);
  expect(result.current.chrome.transcript).toHaveLength(1);
  act(() => result.current.advance());
  expect(result.current.index).toBe(2);
  expect(result.current.chrome.transcript).toHaveLength(2);
  act(() => result.current.back());
  expect(result.current.index).toBe(1);
  expect(result.current.chrome.transcript).toHaveLength(1);
  act(() => result.current.restart());
  expect(result.current.index).toBe(0);
  expect(result.current.assist.guidances).toHaveLength(0);
});

test("a retained restart callback cannot reset a newer position or replacement recording", () => {
  const { result, rerender } = renderHook(({ script }) => useGuidedDemo(script), { initialProps: { script: guidedDemoScript } });
  const oldRestart = result.current.restart;
  act(() => result.current.advance());
  act(oldRestart);
  expect(result.current.index).toBe(1);
  const replacedRestart = result.current.restart;
  rerender({ script: { ...guidedDemoScript, packageId: "replacement-story" } });
  const replacementGeneration = result.current.generation;
  act(replacedRestart);
  expect(result.current.generation).toBe(replacementGeneration);
  expect(result.current.index).toBe(0);
});

test("recorded approval clears a gate whose ID differs from its execution and rewind restores it", () => {
  const script = structuredClone(guidedDemoScript);
  for (const checkpoint of script.checkpoints) {
    if (checkpoint.target.surface === "gate") checkpoint.target.entityId = "separate-gate-id";
    for (const event of checkpoint.events) if (event.payload.type === "gate_pending") {
      event.payload.gate.id = "separate-gate-id";
      event.payload.gate.gateId = "separate-gate-id";
    }
  }
  const { result } = renderHook(() => useGuidedDemo(script));
  for (let index = 0; index < 6; index++) act(() => result.current.advance());
  expect(result.current.error).toBeNull();
  expect(Object.keys(result.current.assist.pendingGates)).toEqual(["separate-gate-id"]);
  act(() => result.current.approve(result.current.approvableExecutionIds[0]!));
  expect(result.current.index).toBe(7);
  expect(Object.keys(result.current.assist.pendingGates)).toEqual([]);
  act(() => result.current.back());
  expect(Object.keys(result.current.assist.pendingGates)).toEqual(["separate-gate-id"]);
});

test("replay creates no live client connection or command", () => {
  const connect = vi.spyOn(HeadlessCompanionClient.prototype, "connect");
  const ask = vi.spyOn(HeadlessCompanionClient.prototype, "ask");
  const fetch = vi.spyOn(window, "fetch");
  const { result, unmount } = renderHook(() => useGuidedDemo(guidedDemoScript));
  expect(result.current).not.toHaveProperty("client");
  act(() => result.current.advance());
  unmount();
  expect(connect).not.toHaveBeenCalled();
  expect(ask).not.toHaveBeenCalled();
  expect(fetch).not.toHaveBeenCalled();
});

test("invalid scripts stop navigation without a live fallback", () => {
  const script = { ...guidedDemoScript, checkpoints: [{ ...guidedDemoScript.checkpoints[0]!, target: { surface: "guidance" as const, entityId: "missing" } }] };
  const { result } = renderHook(() => useGuidedDemo(script));
  expect(result.current.error).toMatch(/target/i);
  act(() => result.current.advance());
  expect(result.current.index).toBe(0);
});

test("before-first and restart retain recording identity with an empty prefix", () => {
  const { result } = renderHook(() => useGuidedDemo(guidedDemoScript, -1));
  const conversationId = guidedDemoScript.checkpoints[0]!.events[0]!.conversationId;
  expect(result.current.index).toBe(-1);
  expect(result.current.assist.conversationId).toBe(conversationId);
  expect(result.current.events).toEqual([]);
  act(() => result.current.advance());
  expect(result.current.index).toBe(0);
  act(() => result.current.restart());
  expect(result.current.index).toBe(-1);
  expect(result.current.assist.conversationId).toBe(conversationId);
  expect(result.current.events).toEqual([]);
});

test("only the pending execution with recorded running and completion can advance", () => {
  const { result } = renderHook(() => useGuidedDemo(guidedDemoScript));
  const gateIndex = guidedDemoScript.checkpoints.findIndex(step => step.id === "gate");
  for (let i = 0; i < gateIndex; i++) act(() => result.current.advance());
  const executionId = result.current.approvableExecutionIds[0]!;
  expect(executionId).toBeTruthy();
  act(() => result.current.approve("stale-execution"));
  expect(result.current.index).toBe(gateIndex);
  act(() => { result.current.approve(executionId); result.current.approve(executionId); });
  expect(result.current.index).toBe(gateIndex + 1);
  act(() => result.current.approve(executionId));
  expect(result.current.index).toBe(gateIndex + 1);
});

test("approval stays unavailable when the next checkpoint has no recorded completion", () => {
  const script = structuredClone(guidedDemoScript);
  const gateIndex = script.checkpoints.findIndex(step => step.id === "gate");
  script.checkpoints[gateIndex + 1]!.events = script.checkpoints[gateIndex + 1]!.events.filter(event => event.payload.type !== "tool_execution" || event.payload.execution.state !== "COMPLETED");
  const { result } = renderHook(() => useGuidedDemo(script));
  for (let i = 0; i < gateIndex; i++) act(() => result.current.advance());
  expect(result.current.approvableExecutionIds).toEqual([]);
  const pending = Object.values(result.current.assist.pendingGates)[0]!;
  act(() => result.current.approve(pending.executionId));
  expect(result.current.index).toBe(gateIndex);
});

test("an approval callback retained from an earlier position cannot move the current story", () => {
  const { result } = renderHook(() => useGuidedDemo(guidedDemoScript));
  const gateIndex = guidedDemoScript.checkpoints.findIndex(step => step.id === "gate");
  for (let i = 0; i < gateIndex; i++) act(() => result.current.advance());
  const oldApprove = result.current.approve;
  const executionId = result.current.approvableExecutionIds[0]!;
  act(() => result.current.restart());
  act(() => oldApprove(executionId));
  expect(result.current.index).toBe(0);
});
