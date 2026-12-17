import { act, renderHook, waitFor } from "@testing-library/react";
import { StrictMode, type PropsWithChildren } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CallResponse } from "../hosts/paired/roomApi";
import type { VoiceConnectionEvent } from "./VoiceMediaConnection";
import type { VoiceResourceEvent, VoiceResourcePort } from "./VoiceMediaResources";
import { useVoiceCall } from "./useVoiceCall";

const fakes = vi.hoisted(() => ({
  connections: [] as Array<{
    close: ReturnType<typeof vi.fn>;
    connect: ReturnType<typeof vi.fn>;
    emit: (event: VoiceConnectionEvent) => void;
    markCallActive: ReturnType<typeof vi.fn>;
    options: {
      onEvent: (event: VoiceConnectionEvent) => void;
      resources: VoiceResourcePort;
    };
    pauseForReconnect: ReturnType<typeof vi.fn>;
    resumeAfterReconnect: ReturnType<typeof vi.fn>;
    resumePlayback: ReturnType<typeof vi.fn>;
    setMuted: ReturnType<typeof vi.fn>;
  }>,
  disposePrepared: vi.fn(),
  log: [] as string[],
  preflight: vi.fn(),
  takePrepared: vi.fn(),
}));

vi.mock("./VoiceMediaConnection", () => ({
  VoiceMediaConnection: class FakeVoiceMediaConnection {
    readonly options: {
      onEvent: (event: VoiceConnectionEvent) => void;
      resources: VoiceResourcePort;
    };
    close = vi.fn(async ({ closeResources }: { closeResources: boolean }) => {
      fakes.log.push(`connection.close:${String(closeResources)}`);
      fakes.log.push("listener.removed");
      if (closeResources) await this.options.resources.close();
    });
    connect = vi.fn(() => fakes.log.push("connection.connect"));
    markCallActive = vi.fn();
    pauseForReconnect = vi.fn();
    resumeAfterReconnect = vi.fn();
    resumePlayback = vi.fn(async () => undefined);
    setMuted = vi.fn();

    constructor(options: {
      onEvent: (event: VoiceConnectionEvent) => void;
      resources: VoiceResourcePort;
    }) {
      this.options = options;
      fakes.connections.push(this);
    }

    emit(event: VoiceConnectionEvent) {
      this.options.onEvent(event);
    }
  },
}));

vi.mock("./VoiceMediaResources", () => ({
  preflightVoiceMedia: (...args: unknown[]) => fakes.preflight(...args),
  VoicePlaybackBlockedError: class VoicePlaybackBlockedError extends Error {},
}));

vi.mock("./preparedMedia", () => ({
  disposePreparedVoiceMedia: (...args: unknown[]) => fakes.disposePrepared(...args),
  takePreparedVoiceMedia: (...args: unknown[]) => fakes.takePrepared(...args),
}));

class FakeResources implements VoiceResourcePort {
  closed = false;
  muted = true;
  private readonly name: string;
  private readonly closeGate: Promise<void> | undefined;

  constructor(name: string, closeGate?: Promise<void>) {
    this.name = name;
    this.closeGate = closeGate;
  }

  async close() {
    fakes.log.push(`${this.name}.close.begin`);
    await this.closeGate;
    this.closed = true;
    fakes.log.push(`${this.name}.close.complete`);
  }
  onEvent(_listener: (event: VoiceResourceEvent) => void) {
    return () => undefined;
  }
  playPeerFrame(_frame: ArrayBuffer) {}
  resetPlayback() {}
  async resumePlayback() {}
  setFrameListener(_listener: ((frame: ArrayBuffer) => void) | null) {}
  setMuted(muted: boolean) {
    this.muted = muted;
  }
}

const voiceCall: CallResponse = {
  acceptedAt: "2026-08-29T10:00:00Z",
  activeAt: "2026-08-29T10:00:00Z",
  callId: "call-001",
  createdAt: "2026-08-29T10:00:00Z",
  endedAt: null,
  failureCode: null,
  modality: "voice",
  offerExpiresAt: "2026-08-29T10:05:00Z",
  state: "active",
  updatedAt: "2026-08-29T10:00:00Z",
};

const connectingVoiceCall: CallResponse = {
  ...voiceCall,
  activeAt: null,
  state: "connecting",
};

describe("useVoiceCall", () => {
  beforeEach(() => {
    fakes.connections.length = 0;
    fakes.log.length = 0;
    fakes.disposePrepared.mockReset();
    fakes.preflight.mockReset();
    fakes.takePrepared.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("connects automatically when prepared resources are ready", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );

    await waitFor(() => {
      expect(fakes.connections).toHaveLength(1);
    });

    expect(fakes.log).toEqual(["connection.connect"]);
    expect(result.current.active).toBe(true);

    act(() => {
      fakes.connections[0]?.emit({ type: "live" });
    });

    expect(result.current.state.localConnection).toBe("live");
  });

  it("reconnects upon user request when media needs reconnect", async () => {
    const resources = new FakeResources("reconnected");
    fakes.preflight.mockResolvedValue(resources);

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );

    await act(async () => {
      await result.current.reconnectAudio();
    });

    expect(fakes.connections).toHaveLength(1);
    expect(fakes.log).toContain("connection.connect");
  });

  it("opens a prepared media leg while the server call is connecting and waits for active truth", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    const options = {
      call: connectingVoiceCall,
      controllerEpoch: 1,
      controllerId: "ctrl-123",
      latestSequence: 0,
      replayReady: true,
      role: "caller" as const,
    };
    const { result, rerender } = renderHook(
      ({ call }: { call: CallResponse }) => useVoiceCall({ ...options, call }),
      { initialProps: { call: connectingVoiceCall } },
    );

    await waitFor(() => expect(fakes.connections).toHaveLength(1));
    expect(fakes.connections[0]?.connect).toHaveBeenCalledOnce();
    expect(fakes.connections[0]?.markCallActive).not.toHaveBeenCalled();

    act(() => {
      fakes.connections[0]?.emit({ generation: 1, peerConnection: "awaiting", type: "ready" });
    });
    expect(result.current.state.localConnection).toBe("connecting");
    expect(result.current.state.peerConnection).toBe("awaiting");

    rerender({ call: voiceCall });
    expect(fakes.connections[0]?.markCallActive).toHaveBeenCalledOnce();

    rerender({ call: { ...voiceCall, state: "reconnecting" } });
    expect(fakes.connections[0]?.pauseForReconnect).toHaveBeenCalledOnce();
    rerender({ call: voiceCall });
    expect(fakes.connections[0]?.markCallActive).toHaveBeenCalledTimes(2);
  });

  it("does not open media until actual replay recovery completes", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    const { rerender } = renderHook(
      ({ replayReady }: { replayReady: boolean }) => useVoiceCall({
        call: connectingVoiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 7,
        replayReady,
        role: "agent",
      }),
      { initialProps: { replayReady: false } },
    );

    expect(fakes.connections).toHaveLength(0);
    expect(fakes.takePrepared).not.toHaveBeenCalled();

    rerender({ replayReady: true });
    await waitFor(() => expect(fakes.connections).toHaveLength(1));
  });

  it("applies already-active server truth when replay becomes ready after mount", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    const { rerender } = renderHook(
      ({ replayReady }: { replayReady: boolean }) => useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 7,
        replayReady,
        role: "caller",
      }),
      { initialProps: { replayReady: false } },
    );

    rerender({ replayReady: true });

    await waitFor(() => expect(fakes.connections).toHaveLength(1));
    expect(fakes.connections[0]?.markCallActive).toHaveBeenCalledOnce();
  });

  it("keeps one prepared-media owner through StrictMode replay and closes it on unmount", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValueOnce(resources);
    const wrapper = ({ children }: PropsWithChildren) => <StrictMode>{children}</StrictMode>;
    const view = renderHook(() => useVoiceCall({
      call: connectingVoiceCall,
      controllerEpoch: 1,
      controllerId: "ctrl-123",
      latestSequence: 0,
      replayReady: true,
      role: "caller",
    }), { wrapper });

    await waitFor(() => expect(fakes.connections).toHaveLength(1));
    expect(fakes.connections[0]?.close).not.toHaveBeenCalled();
    expect(resources.closed).toBe(false);

    view.unmount();
    await waitFor(() => expect(fakes.connections[0]?.close).toHaveBeenCalledOnce());
    expect(resources.closed).toBe(true);
  });

  it("renders interleaved interim and final transcript rows for both speakers, settled by identity", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );

    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    const transcript = {
      callId: voiceCall.callId,
      generation: 1,
      role: "caller" as const,
      schemaVersion: "media_protocol_v1" as const,
      text: "Hello",
      transcriptId: "caller-one",
      type: "transcript.interim" as const,
    };

    act(() => {
      fakes.connections[0]?.emit({ transcript, type: "transcript" });
      fakes.connections[0]?.emit({
        transcript: { ...transcript, role: "agent" as const, text: "Welcome", transcriptId: "agent-one" },
        type: "transcript",
      });
      fakes.connections[0]?.emit({
        transcript: { ...transcript, text: "Hello!", type: "transcript.provisional-final" as const },
        type: "transcript",
      });
    });

    // Settled by transcriptId (server identity), never by text: the caller's
    // row updates in place and the agent's row stays a separate entry.
    expect(result.current.state.provisionalTranscripts).toEqual([
      { authorRole: "end_user", final: true, messageId: "caller-one", text: "Hello!" },
      { authorRole: "human_agent", final: false, messageId: "agent-one", text: "Welcome" },
    ]);

    act(() => {
      fakes.connections[0]?.emit({ reason: "device", type: "replace" });
    });
    expect(result.current.state.provisionalTranscripts).toEqual([]);
  });

  it("automatically recovers a retryable paired close without a click", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    act(() => {
      fakes.connections[0]?.emit({
        message: "The audio connection was interrupted. Reconnect audio to continue.",
        retryable: true,
        type: "error",
      });
    });
    // Silent recovery in progress: the manual control must not appear yet.
    expect(result.current.state.needsReconnect).toBe(false);
    expect(result.current.state.localConnection).toBe("reconnecting");
    expect(fakes.connections).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });

    expect(fakes.preflight).toHaveBeenCalledOnce();
    expect(fakes.connections).toHaveLength(2);
    expect(fakes.connections[1]?.connect).toHaveBeenCalledOnce();
  });

  it("recovers a paired replacement once even when the same failure emits error and replace", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    act(() => {
      // Device loss reports both a retryable error and a replacement for the
      // same underlying failure; the scheduler absorbs the duplicate signal.
      fakes.connections[0]?.emit({
        message: "The microphone disconnected. Reconnect it, then reconnect audio.",
        retryable: true,
        type: "error",
      });
      fakes.connections[0]?.emit({ reason: "device", type: "replace" });
    });
    expect(result.current.state.needsReconnect).toBe(false);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });

    expect(fakes.preflight).toHaveBeenCalledOnce();
    expect(fakes.connections).toHaveLength(2);
  });

  it("shows the paired manual reconnect control only once the backoff is exhausted", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    const delays = [500, 1_000, 2_000, 4_000, 8_000];
    for (const [index, delay] of delays.entries()) {
      act(() => {
        fakes.connections[index]?.emit({
          message: "The audio connection was interrupted. Reconnect audio to continue.",
          retryable: true,
          type: "error",
        });
      });
      expect(result.current.state.needsReconnect).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(delay);
      });
      expect(fakes.connections).toHaveLength(index + 2);
    }

    // The sixth failure exhausts the five-attempt budget: no further socket,
    // and the manual control finally appears.
    act(() => {
      fakes.connections[5]?.emit({
        message: "The audio connection was interrupted. Reconnect audio to continue.",
        retryable: true,
        type: "error",
      });
    });
    expect(result.current.state.needsReconnect).toBe(true);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(fakes.connections).toHaveLength(6);
  });

  it("resets paired retry attempts after the recovered connection reaches live", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    act(() => {
      fakes.connections[0]?.emit({
        message: "The audio connection was interrupted. Reconnect audio to continue.",
        retryable: true,
        type: "error",
      });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(fakes.connections).toHaveLength(2);

    // The recovered connection reaches live: the attempt count resets to 0.
    act(() => {
      fakes.connections[1]?.emit({ type: "live" });
    });

    act(() => {
      fakes.connections[1]?.emit({
        message: "The audio connection was interrupted. Reconnect audio to continue.",
        retryable: true,
        type: "error",
      });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(499);
    });
    expect(fakes.connections).toHaveLength(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(fakes.connections).toHaveLength(3);
  });

  it("cancels a pending paired auto-retry when the call ends", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    const { rerender } = renderHook(
      ({ call }: { call: CallResponse }) =>
        useVoiceCall({
          call,
          controllerEpoch: 1,
          controllerId: "ctrl-123",
          latestSequence: 0,
          replayReady: true,
          role: "caller",
        }),
      { initialProps: { call: voiceCall } },
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    act(() => {
      fakes.connections[0]?.emit({
        message: "The audio connection was interrupted. Reconnect audio to continue.",
        retryable: true,
        type: "error",
      });
    });
    rerender({ call: { ...voiceCall, endedAt: "2026-08-29T10:01:00Z", state: "complete" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    // Retry must not resurrect an ended call: no recovery socket ever opens.
    expect(fakes.connections).toHaveLength(1);
    expect(fakes.preflight).not.toHaveBeenCalled();
  });

  it("does not automatically retry a nonretryable paired close", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    fakes.preflight.mockImplementation(async () => new FakeResources("retry"));

    const { result } = renderHook(() =>
      useVoiceCall({
        call: voiceCall,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    vi.useFakeTimers();
    act(() => {
      fakes.connections[0]?.emit({
        message: "This browser is not authorized for that audio connection.",
        retryable: false,
        type: "error",
      });
    });
    expect(result.current.state.needsReconnect).toBe(false);
    expect(result.current.state.errorMessage).toMatch(/not authorized/i);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(fakes.connections).toHaveLength(1);
    expect(fakes.preflight).not.toHaveBeenCalled();
  });

  it("closes the exact connection once on terminal state and unmount", async () => {
    const resources = new FakeResources("prepared");
    fakes.takePrepared.mockReturnValue(resources);
    const { rerender, unmount } = renderHook(
      ({ call }: { call: CallResponse }) => useVoiceCall({
        call,
        controllerEpoch: 1,
        controllerId: "ctrl-123",
        latestSequence: 0,
        replayReady: true,
        role: "caller",
      }),
      { initialProps: { call: connectingVoiceCall } },
    );
    await waitFor(() => expect(fakes.connections).toHaveLength(1));

    rerender({ call: { ...voiceCall, endedAt: "2026-08-29T10:01:00Z", state: "complete" } });
    await waitFor(() => expect(fakes.connections[0]?.close).toHaveBeenCalledOnce());
    unmount();
    await Promise.resolve();

    expect(fakes.connections[0]?.close).toHaveBeenCalledOnce();
    expect(resources.closed).toBe(true);
  });
});
