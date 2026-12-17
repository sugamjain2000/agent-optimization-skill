import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.useRealTimers();
});

import type { PresenterCallResponse } from "../hosts/console/presenterApi";
import type {
  PresenterVoiceConnectionEvent,
  PresenterVoiceConnectionOptions,
} from "./PresenterVoiceConnection";
import type { VoiceResourceEvent, VoiceResourcePort } from "./VoiceMediaResources";
import { usePresenterVoiceCall } from "./usePresenterVoiceCall";
import { PresenterVoiceComposer } from "../hosts/console/PresenterVoiceComposer";

class FakeResources implements VoiceResourcePort {
  closed = false;
  close = vi.fn(async () => { this.closed = true; });
  frameListener: ((frame: ArrayBuffer) => void) | null = null;
  muted = true;
  onEvent(_listener: (event: VoiceResourceEvent) => void) { return () => undefined; }
  playPeerFrame(_frame: ArrayBuffer) {}
  resetPlayback() {}
  async resumePlayback() {}
  setFrameListener(listener: ((frame: ArrayBuffer) => void) | null) {
    this.frameListener = listener;
  }
  setMuted(muted: boolean) { this.muted = muted; }
}

class FakeConnection {
  close = vi.fn(async ({ closeResources }: { closeResources: boolean }) => {
    if (closeResources) await this.options.resources.close();
  });
  connect = vi.fn();
  markCallActive = vi.fn();
  pauseForReconnect = vi.fn();
  beginSpeak = vi.fn(() => true);
  endSpeak = vi.fn(() => true);
  setAgentMuted = vi.fn();

  constructor(readonly options: PresenterVoiceConnectionOptions) {}

  emit(event: PresenterVoiceConnectionEvent) {
    this.options.onEvent(event);
  }
}

const activeVoiceCall: PresenterCallResponse = {
  callId: "presenter-call-one",
  modality: "voice",
  audioTransport: "browser_microphone",
  state: "active",
  createdAt: "2026-08-29T10:00:00Z",
  updatedAt: "2026-08-29T10:00:01Z",
  acceptedAt: "2026-08-29T10:00:00Z",
  activeAt: "2026-08-29T10:00:01Z",
  endedAt: null,
  failureCode: null,
};
const connectingVoiceCall: PresenterCallResponse = {
  ...activeVoiceCall,
  activeAt: null,
  state: "connecting",
};

function options(
  prepareResources: () => Promise<VoiceResourcePort>,
  connections: FakeConnection[],
) {
  return {
    authority: { controllerId: "presenter-controller", epoch: 4 },
    call: null as PresenterCallResponse | null,
    createConnection: (value: PresenterVoiceConnectionOptions) => {
      const connection = new FakeConnection(value);
      connections.push(connection);
      return connection;
    },
    latestSequence: 2,
    prepareResources,
    replayReady: false,
  };
}

describe("usePresenterVoiceCall", () => {
  it("opens no media connections or microphone for a phone-transport call", async () => {
    const resources = new FakeResources();
    const prepare = vi.fn().mockResolvedValue(resources);
    const connections: FakeConnection[] = [];
    const base = options(prepare, connections);
    const phoneCall: PresenterCallResponse = {
      ...activeVoiceCall,
      audioTransport: "twilio_phone",
    };

    const { result } = renderHook(() => usePresenterVoiceCall({
      ...base,
      call: phoneCall,
      replayReady: true,
    }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(connections).toHaveLength(0);
    expect(prepare).not.toHaveBeenCalled();
    expect(result.current.active).toBe(false);
    expect(result.current.state.ready).toBe(false);
  });

  it("reports held resources until terminal-call teardown actually completes", async () => {
    const resources = new FakeResources();
    let release!: () => void;
    resources.close.mockImplementation(() => new Promise<void>(resolve => { release = () => { resources.closed = true; resolve(); }; }));
    const connections: FakeConnection[] = [];
    const base = options(async () => resources, connections);
    const { result, rerender } = renderHook(({ call }) => usePresenterVoiceCall({ ...base, call, initialResources: resources, replayReady: true }), {
      initialProps: { call: activeVoiceCall },
    });
    await waitFor(() => expect(connections).toHaveLength(1));
    expect(result.current.resourcesHeld).toBe(true);
    rerender({ call: { ...activeVoiceCall, state: "complete" } });
    await waitFor(() => expect(resources.close).toHaveBeenCalled());
    expect(result.current.resourcesHeld).toBe(true);
    await act(async () => release());
    await waitFor(() => expect(result.current.resourcesHeld).toBe(false));
    // Modality stays voice; the explicit resource status is the transition guard.
    expect(result.current.active).toBe(true);
  });

  it("holds the latched route across composer replacement and stray releases; blur still releases", async () => {
    const resources = new FakeResources();
    const connections: FakeConnection[] = [];
    const base = options(async () => resources, connections);
    const addListener = vi.spyOn(window, "addEventListener");
    const removeListener = vi.spyOn(window, "removeEventListener");

    function Harness({ revision }: { revision: number }) {
      const voice = usePresenterVoiceCall({
        ...base,
        call: activeVoiceCall,
        initialResources: resources,
        replayReady: true,
      });
      return <PresenterVoiceComposer
        key={revision}
        beginSpeak={voice.beginSpeak}
        endSpeak={voice.endSpeak}
        ready={voice.state.ready}
        state={voice.state}
      />;
    }

    const view = render(<Harness revision={1} />);
    await waitFor(() => expect(connections).toHaveLength(1));
    connections[0]!.beginSpeak.mockImplementation(() => {
      resources.setMuted(false);
      return true;
    });
    connections[0]!.endSpeak.mockImplementation(() => {
      resources.setMuted(true);
      return true;
    });
    act(() => connections[0]!.emit({ type: "ready" }));

    const firstCallerRadio = screen.getByRole("radio", { name: "Caller" });
    fireEvent.click(firstCallerRadio);
    expect(connections[0]!.beginSpeak).toHaveBeenCalledWith("caller");
    act(() => connections[0]!.emit({ role: "caller", type: "speak.state" }));
    expect(resources.muted).toBe(false);
    expect(firstCallerRadio).toHaveAttribute("aria-checked", "true");

    // The switch position is derived from connection state, so a replaced
    // composer keeps the routed leg selected.
    view.rerender(<Harness revision={2} />);
    const replacementCallerRadio = screen.getByRole("radio", { name: "Caller" });
    expect(replacementCallerRadio).not.toBe(firstCallerRadio);
    expect(replacementCallerRadio).toHaveAttribute("aria-checked", "true");

    // Stray releases cannot drop a gestureless latched leg — only sliding
    // the switch or losing the window releases the mic.
    fireEvent.pointerUp(window, { pointerId: 41 });
    fireEvent.pointerCancel(window, { pointerId: 51 });
    fireEvent.keyUp(window, { key: " " });
    expect(connections[0]!.endSpeak).not.toHaveBeenCalled();
    expect(replacementCallerRadio).toHaveAttribute("aria-checked", "true");

    act(() => window.dispatchEvent(new Event("blur")));
    expect(connections[0]!.endSpeak).toHaveBeenCalledWith("caller");
    expect(resources.muted).toBe(true);
    await waitFor(() => expect(replacementCallerRadio).toHaveAttribute("aria-checked", "false"));

    // Sliding to Agent latches the agent leg; sliding to Muted releases it.
    const agentRadio = screen.getByRole("radio", { name: "Agent" });
    fireEvent.click(agentRadio);
    expect(connections[0]!.beginSpeak).toHaveBeenCalledWith("agent");
    act(() => connections[0]!.emit({ role: "agent", type: "speak.state" }));
    expect(agentRadio).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("radio", { name: "Muted" }));
    expect(connections[0]!.endSpeak).toHaveBeenLastCalledWith("agent");

    for (const eventName of ["pointerup", "pointercancel", "keyup"] as const) {
      const matchingAdds = addListener.mock.calls.filter(([name]) => name === eventName);
      expect(matchingAdds).toHaveLength(1);
    }
    view.unmount();
    for (const eventName of ["pointerup", "pointercancel", "keyup"] as const) {
      const added = addListener.mock.calls.find(([name]) => name === eventName);
      const removed = removeListener.mock.calls.find(([name]) => name === eventName);
      expect(removed?.[1]).toBe(added?.[1]);
    }
    addListener.mockRestore();
    removeListener.mockRestore();
  });

  it("offers gesture-gated voice recovery for a restored call without starting a lifecycle", async () => {
    const resources = new FakeResources();
    const prepare = vi.fn()
      .mockRejectedValueOnce(new Error("Microphone permission was denied."))
      .mockResolvedValueOnce(resources);
    const connections: FakeConnection[] = [];
    const base = options(prepare, connections);
    const { result } = renderHook(() => usePresenterVoiceCall({
      ...base,
      call: activeVoiceCall,
      replayReady: true,
    }));

    await waitFor(() => expect(result.current.state.needsUserGesture).toBe(true));
    expect(connections).toHaveLength(0);

    await act(async () => { await result.current.reconnectVoice(); });
    expect(result.current.state.errorMessage).toMatch(/permission was denied/i);
    expect(result.current.state.needsUserGesture).toBe(true);
    expect(connections).toHaveLength(0);

    await act(async () => { await result.current.reconnectVoice(); });
    await waitFor(() => expect(connections).toHaveLength(1));
    expect(prepare).toHaveBeenCalledTimes(2);
    expect(connections[0]?.connect).toHaveBeenCalledOnce();
  });

  it("gets one microphone from the start gesture and preserves it through unknown start recovery", async () => {
    const resources = new FakeResources();
    const prepare = vi.fn(async () => resources);
    const connections: FakeConnection[] = [];
    const base = options(prepare, connections);
    const { result, rerender } = renderHook(
      ({ call, replayReady }: { call: PresenterCallResponse | null; replayReady: boolean }) =>
        usePresenterVoiceCall({ ...base, call, replayReady }),
      { initialProps: { call: null as PresenterCallResponse | null, replayReady: false } },
    );

    await act(async () => { expect(await result.current.prepareVoice()).toBe(true); });
    await act(async () => { expect(await result.current.prepareVoice()).toBe(true); });
    expect(prepare).toHaveBeenCalledOnce();

    rerender({ call: activeVoiceCall, replayReady: true });
    await waitFor(() => expect(connections).toHaveLength(1));
    expect(connections[0]?.connect).toHaveBeenCalledOnce();
    expect(connections[0]?.markCallActive).toHaveBeenCalled();
    expect(prepare).toHaveBeenCalledOnce();
  });

  it("reconnects both legs with the same mic and a fresh shared media session", async () => {
    const resources = new FakeResources();
    const prepare = vi.fn(async () => resources);
    const connections: FakeConnection[] = [];
    const base = options(prepare, connections);
    const { result, rerender } = renderHook(
      ({ call }: { call: PresenterCallResponse | null }) =>
        usePresenterVoiceCall({ ...base, call, replayReady: true }),
      { initialProps: { call: null as PresenterCallResponse | null } },
    );
    await act(async () => { await result.current.prepareVoice(); });
    rerender({ call: activeVoiceCall });
    await waitFor(() => expect(connections).toHaveLength(1));
    act(() => connections[0]?.emit({ reason: "socket", retryable: true, type: "replace" }));

    await act(async () => { await result.current.reconnectVoice(); });
    await waitFor(() => expect(connections).toHaveLength(2));
    expect(connections[1]?.options.mediaSessionId)
      .not.toBe(connections[0]?.options.mediaSessionId);
    expect(prepare).toHaveBeenCalledOnce();
  });

  it("enables PTT from WebSocket active truth while the REST snapshot is still connecting", async () => {
    const resources = new FakeResources();
    const connections: FakeConnection[] = [];
    const base = options(async () => resources, connections);
    const { result } = renderHook(() => usePresenterVoiceCall({
      ...base,
      call: connectingVoiceCall,
      initialResources: resources,
      replayReady: true,
    }));
    await waitFor(() => expect(connections).toHaveLength(1));

    act(() => connections[0]?.emit({ type: "ready" }));

    expect(result.current.state.ready).toBe(true);
    act(() => { expect(result.current.beginSpeak("caller")).toBe(true); });
    expect(connections[0]?.beginSpeak).toHaveBeenCalledWith("caller");
    expect(result.current.beginSpeak("agent")).toBe(false);
    act(() => result.current.endSpeak("agent"));
    expect(connections[0]?.endSpeak).not.toHaveBeenCalled();
    act(() => result.current.endSpeak("caller"));
    expect(connections[0]?.endSpeak).toHaveBeenCalledWith("caller");
  });

  it("releases press-to-talk on blur and hidden visibility, then cleans resources once", async () => {
    const resources = new FakeResources();
    const connections: FakeConnection[] = [];
    const base = options(async () => resources, connections);
    const view = renderHook(() => usePresenterVoiceCall({
      ...base,
      call: activeVoiceCall,
      replayReady: true,
      initialResources: resources,
    }));
    await waitFor(() => expect(connections).toHaveLength(1));
    act(() => connections[0]?.emit({ type: "ready" }));
    act(() => resultPress(view.result.current.beginSpeak, "caller"));
    act(() => window.dispatchEvent(new Event("blur")));
    expect(connections[0]?.endSpeak).toHaveBeenCalledOnce();

    act(() => resultPress(view.result.current.beginSpeak, "agent"));
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(connections[0]?.endSpeak).toHaveBeenCalledTimes(2);

    view.unmount();
    await waitFor(() => expect(resources.close).toHaveBeenCalledOnce());
  });

  it("closes a microphone that resolves after unmount without retaining it", async () => {
    const resources = new FakeResources();
    let resolve!: (value: VoiceResourcePort) => void;
    const delayed = new Promise<VoiceResourcePort>((done) => { resolve = done; });
    const connections: FakeConnection[] = [];
    const base = options(() => delayed, connections);
    const view = renderHook(() => usePresenterVoiceCall(base));

    let prepared!: Promise<boolean>;
    act(() => { prepared = view.result.current.prepareVoice(); });
    view.unmount();
    resolve(resources);

    await expect(prepared).resolves.toBe(false);
    expect(resources.close).toHaveBeenCalledOnce();
    expect(connections).toHaveLength(0);
  });

  it("closes a late microphone after presenter authority is lost", async () => {
    const resources = new FakeResources();
    let resolve!: (value: VoiceResourcePort) => void;
    const delayed = new Promise<VoiceResourcePort>((done) => { resolve = done; });
    const connections: FakeConnection[] = [];
    const base = options(() => delayed, connections);
    const { result, rerender } = renderHook(
      ({ authority }: { authority: { controllerId: string; epoch: number } | null }) =>
        usePresenterVoiceCall({ ...base, authority }),
      { initialProps: {
        authority: base.authority as { controllerId: string; epoch: number } | null,
      } },
    );

    let prepared!: Promise<boolean>;
    act(() => { prepared = result.current.prepareVoice(); });
    rerender({ authority: null });
    resolve(resources);

    await expect(prepared).resolves.toBe(false);
    expect(resources.close).toHaveBeenCalledOnce();
    expect(connections).toHaveLength(0);
  });

  it("waits for the old authority connection to close before the replacement owns PCM", async () => {
    const resources = new FakeResources();
    let resolveOldClose!: () => void;
    const oldClose = new Promise<void>((resolve) => { resolveOldClose = resolve; });
    const listeners = [vi.fn(), vi.fn()];
    const connections: Array<{
      close: ReturnType<typeof vi.fn>;
      connect: ReturnType<typeof vi.fn>;
      emit(event: PresenterVoiceConnectionEvent): void;
    }> = [];
    const createConnection = vi.fn((connectionOptions: PresenterVoiceConnectionOptions) => {
      const index = connections.length;
      const connection = {
        beginSpeak: vi.fn(() => true),
        close: vi.fn(async () => {
          if (index === 0) await oldClose;
          connectionOptions.resources.setFrameListener(null);
        }),
        connect: vi.fn(() => {
          connectionOptions.resources.setFrameListener(listeners[index] ?? null);
        }),
        endSpeak: vi.fn(() => true),
        emit: (event: PresenterVoiceConnectionEvent) => connectionOptions.onEvent(event),
        markCallActive: vi.fn(),
        pauseForReconnect: vi.fn(),
        setAgentMuted: vi.fn(),
      };
      connections.push(connection);
      return connection;
    });
    const { result, rerender } = renderHook(
      ({ epoch }: { epoch: number }) => usePresenterVoiceCall({
        authority: { controllerId: "presenter-controller", epoch },
        call: activeVoiceCall,
        createConnection,
        initialResources: resources,
        latestSequence: 2,
        prepareResources: async () => resources,
        replayReady: true,
      }),
      { initialProps: { epoch: 4 } },
    );
    await waitFor(() => expect(connections).toHaveLength(1));
    expect(resources.frameListener).toBe(listeners[0]);
    act(() => connections[0]!.emit({ type: "ready" }));
    expect(result.current.state.ready).toBe(true);

    rerender({ epoch: 5 });
    expect(result.current.state.ready).toBe(false);
    await waitFor(() => expect(connections[0]?.close).toHaveBeenCalledOnce());
    expect(connections).toHaveLength(1);
    expect(resources.frameListener).toBe(listeners[0]);

    resolveOldClose();
    await waitFor(() => expect(connections).toHaveLength(2));
    expect(resources.frameListener).toBe(listeners[1]);
    resources.frameListener?.(new ArrayBuffer(641));
    expect(listeners[0]).not.toHaveBeenCalled();
    expect(listeners[1]).toHaveBeenCalledOnce();
  });

  it("times out a stalled microphone prompt, restores Start readiness, and releases late grants", async () => {
    vi.useFakeTimers();
    const resources = new FakeResources();
    let resolvePrompt!: (value: VoiceResourcePort) => void;
    const stalledPrompt = new Promise<VoiceResourcePort>((done) => {
      resolvePrompt = done;
    });
    const connections: FakeConnection[] = [];
    const base = options(() => stalledPrompt, connections);
    const { result } = renderHook(() => usePresenterVoiceCall({
      ...base,
      permissionTimeoutMs: 20_000,
    }));

    let preparedPromise!: Promise<boolean>;
    act(() => {
      preparedPromise = result.current.prepareVoice();
    });
    expect(result.current.preparing).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });

    const success = await preparedPromise;
    expect(success).toBe(false);
    expect(result.current.preparing).toBe(false);
    expect(result.current.state.errorMessage).toContain("Microphone permission prompt timed out");
    expect(result.current.resourcesHeld).toBe(false);

    await act(async () => {
      resolvePrompt(resources);
    });

    expect(resources.close).toHaveBeenCalledOnce();
    expect(result.current.resourcesHeld).toBe(false);
  });
});

function resultPress(
  beginSpeak: (role: "caller" | "agent") => boolean,
  role: "caller" | "agent",
): void {
  expect(beginSpeak(role)).toBe(true);
}

it("keeps drafts per speaker, clears them on recovery, and fences replaced connections", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { result } = renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));
  const transcript = { type: "transcript.interim" as const, callId: activeVoiceCall.callId, generation: 1,
    role: "caller" as const, text: "Hello", transcriptId: "caller-one", schemaVersion: "media_protocol_v1" as const };
  act(() => {
    connections[0]!.emit({ type: "ready" });
    connections[0]!.emit({ type: "transcript", transcript });
    connections[0]!.emit({ type: "transcript", transcript: { ...transcript, role: "agent", text: "Welcome", transcriptId: "agent-one" } });
    connections[0]!.emit({ type: "transcript", transcript: { ...transcript, type: "transcript.provisional-final", text: "Hello!" } });
  });
  expect(result.current.state.provisionalTranscripts).toEqual([
    { messageId: "caller-one", authorRole: "end_user", text: "Hello!", final: true },
    { messageId: "agent-one", authorRole: "human_agent", text: "Welcome", final: false },
  ]);
  act(() => connections[0]!.emit({ type: "replace", reason: "socket", retryable: true }));
  expect(result.current.state.provisionalTranscripts).toEqual([]);
  await act(async () => result.current.reconnectVoice());
  await waitFor(() => expect(connections).toHaveLength(2));
  act(() => connections[0]!.emit({ type: "transcript", transcript }));
  expect(result.current.state.provisionalTranscripts).toEqual([]);
});

it("preserves agent mute through recovery and blocks duplicate reconnects through the handshake", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { result } = renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));
  act(() => connections[0]!.emit({ type: "ready" }));
  act(() => { result.current.beginSpeak("agent"); result.current.toggleMute(); });
  expect(result.current.state.muted).toBe(true);
  expect(result.current.state.requestedRole).toBeNull();
  expect(result.current.beginSpeak("agent")).toBe(false);
  expect(connections[0]!.setAgentMuted).toHaveBeenLastCalledWith(true);
  await act(async () => { await Promise.all([result.current.reconnectVoice(), result.current.reconnectVoice()]); });
  await waitFor(() => expect(connections).toHaveLength(2));
  expect(result.current.state.reconnecting).toBe(true);
  expect(connections[1]!.options.callId).toBe(activeVoiceCall.callId);
  expect(connections[1]!.setAgentMuted).toHaveBeenCalledWith(true);
  await act(async () => result.current.reconnectVoice());
  expect(connections).toHaveLength(2);
  act(() => connections[1]!.emit({ type: "ready" }));
  expect(result.current.state.reconnecting).toBe(false);
  expect(result.current.state.muted).toBe(true);
  act(() => result.current.toggleMute());
  expect(result.current.state.muted).toBe(false);
  expect(connections[1]!.beginSpeak).not.toHaveBeenCalled();
});

it("automatically reconnects after a retryable presenter socket replace, without a manual click", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { result } = renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  act(() => connections[0]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  // Silent recovery in progress: neither flag would surface a manual button.
  expect(result.current.state.needsReconnect).toBe(false);
  expect(result.current.state.reconnecting).toBe(false);
  expect(connections).toHaveLength(1);

  await act(async () => { await vi.advanceTimersByTimeAsync(500); });

  expect(connections).toHaveLength(2);
  expect(connections[1]?.connect).toHaveBeenCalledOnce();
});

it("automatically recovers a scheduled presenter replacement the same way as a retryable close", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  // "backpressure" is the scheduled/proactive replacement path, distinct
  // from an ordinary socket close, but recovers through the same schedule.
  act(() => connections[0]!.emit({ reason: "backpressure", retryable: true, type: "replace" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(500); });

  expect(connections).toHaveLength(2);
});

it("shows the manual presenter reconnect control only once the backoff is exhausted", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { result } = renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  const delays = [500, 1_000, 2_000, 4_000, 8_000];
  for (const [index, delay] of delays.entries()) {
    act(() => connections[index]!.emit({ reason: "socket", retryable: true, type: "replace" }));
    expect(result.current.state.needsReconnect).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(delay); });
    expect(connections).toHaveLength(index + 2);
  }

  // The sixth failure exhausts the five-attempt budget: no further socket,
  // and the manual control finally appears.
  act(() => connections[5]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  expect(result.current.state.needsReconnect).toBe(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  expect(connections).toHaveLength(6);
});

it("resets the presenter retry attempt count after a successful reconnect", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  act(() => connections[0]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(500); });
  expect(connections).toHaveLength(2);

  // The recovered connection reaches ready: the attempt count resets to 0.
  act(() => connections[1]!.emit({ type: "ready" }));

  act(() => connections[1]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(499); });
  expect(connections).toHaveLength(2);
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(connections).toHaveLength(3);
});

it("cancels a pending presenter auto-retry when the call ends", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { rerender } = renderHook(
    ({ call }: { call: PresenterCallResponse | null }) =>
      usePresenterVoiceCall({ ...base, call, initialResources: resources, replayReady: true }),
    { initialProps: { call: activeVoiceCall as PresenterCallResponse | null } },
  );
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  act(() => connections[0]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  rerender({ call: { ...activeVoiceCall, state: "complete" } });

  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  expect(connections).toHaveLength(1);
});

it("cancels a pending presenter auto-retry on authority takeover", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { rerender } = renderHook(
    ({ epoch }: { epoch: number }) => usePresenterVoiceCall({
      ...base,
      authority: { controllerId: "presenter-controller", epoch },
      call: activeVoiceCall,
      initialResources: resources,
      replayReady: true,
    }),
    { initialProps: { epoch: 4 } },
  );
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  act(() => connections[0]!.emit({ reason: "socket", retryable: true, type: "replace" }));
  rerender({ epoch: 5 });

  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  // The epoch change opens its own fresh connection via connectCurrent, but
  // the retry scheduled under the old epoch must not also fire.
  expect(connections.length).toBeLessThanOrEqual(2);
  const socketReplaceRetries = connections.filter(c => c !== connections[0]).length;
  expect(socketReplaceRetries).toBeLessThanOrEqual(1);
});

it("does not automatically retry a nonretryable presenter close", async () => {
  const resources = new FakeResources();
  const connections: FakeConnection[] = [];
  const base = options(async () => resources, connections);
  const { result } = renderHook(() => usePresenterVoiceCall({ ...base, call: activeVoiceCall, initialResources: resources, replayReady: true }));
  await waitFor(() => expect(connections).toHaveLength(1));

  vi.useFakeTimers();
  act(() => connections[0]!.emit({ message: "This browser is not authorized for presenter audio.", retryable: false, type: "error" }));
  expect(result.current.state.needsReconnect).toBe(false);
  expect(result.current.state.errorMessage).toMatch(/not authorized/i);

  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  expect(connections).toHaveLength(1);
});

it.each(["cleared", "complete", "failed"] as const)("closes a late recovery microphone after the call is %s", async (outcome) => {
  const resources = new FakeResources();
  let finishPreparation!: (resources: VoiceResourcePort) => void;
  const prepare = vi.fn(() => new Promise<VoiceResourcePort>(resolve => { finishPreparation = resolve; }));
  const connections: FakeConnection[] = [];
  const base = options(prepare, connections);
  const { result, rerender } = renderHook(({ call }) => usePresenterVoiceCall({ ...base, call, replayReady: true }), {
    initialProps: { call: activeVoiceCall as PresenterCallResponse | null },
  });
  let recovery!: Promise<void>;
  act(() => { recovery = result.current.reconnectVoice(); });
  await waitFor(() => expect(prepare).toHaveBeenCalledOnce());
  rerender({ call: outcome === "cleared" ? null : { ...activeVoiceCall, state: outcome } });
  await act(async () => { finishPreparation(resources); await recovery; });
  expect(resources.close).toHaveBeenCalledOnce();
  expect(result.current.resourcesHeld).toBe(false);
  expect(result.current.state.reconnecting).toBe(false);
  expect(connections).toHaveLength(0);
});
