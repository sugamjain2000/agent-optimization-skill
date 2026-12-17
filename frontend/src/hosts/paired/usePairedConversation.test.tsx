import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { CallResponse, RoomAccessClient } from "./roomApi";
import { usePairedConversation } from "./usePairedConversation";

afterEach(() => {
  vi.restoreAllMocks();
});

const connectingVoiceCall: CallResponse = {
  acceptedAt: "2026-08-29T12:00:03Z",
  activeAt: null,
  callId: "call_12345678",
  createdAt: "2026-08-29T12:00:00Z",
  endedAt: null,
  failureCode: null,
  modality: "voice",
  offerExpiresAt: "2026-08-29T12:00:30Z",
  state: "connecting",
  updatedAt: "2026-08-29T12:00:03Z",
};

test("reports replay ready only after the authorized initial replay completes", async () => {
  let resolveReplay: ((value: Awaited<ReturnType<RoomAccessClient["getEvents"]>>) => void) | undefined;
  const replay = new Promise<Awaited<ReturnType<RoomAccessClient["getEvents"]>>>(resolve => {
    resolveReplay = resolve;
  });
  const roomClient = {
    getEvents: vi.fn().mockReturnValue(replay),
  } as unknown as RoomAccessClient;
  const { result } = renderHook(() => usePairedConversation({
    authority: { controllerId: "tab_controller_1234", epoch: 2 },
    call: connectingVoiceCall,
    role: "caller",
    roomClient,
  }));

  expect(result.current.replayReady).toBe(false);

  resolveReplay?.({
    conversationId: connectingVoiceCall.callId,
    events: [],
    latestSequence: 0,
    nextSequence: 0,
    replayComplete: true,
  });

  await waitFor(() => expect(result.current.replayReady).toBe(true));
});

test("keeps replay unready and surfaces the bounded failure when recovery fails", async () => {
  const roomClient = {
    getEvents: vi.fn().mockRejectedValue({
      code: "EVENT_REPLAY_UNAVAILABLE",
      message: "Conversation history is unavailable.",
      status: 503,
    }),
  } as unknown as RoomAccessClient;
  const { result } = renderHook(() => usePairedConversation({
    authority: { controllerId: "tab_controller_1234", epoch: 2 },
    call: connectingVoiceCall,
    role: "caller",
    roomClient,
  }));

  await waitFor(() => expect(result.current.notice?.code).toBe("EVENT_REPLAY_UNAVAILABLE"));
  expect(result.current.replayReady).toBe(false);
});

test("agent role hydrates and POSTs /api/v1/translation while caller role never calls /api/v1/translation", async () => {
  const fetchSpy = vi.spyOn(window, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.startsWith("/api/v1/translation?callId=")) {
      return Response.json({
        callId: connectingVoiceCall.callId,
        enabled: false,
        customerLanguage: "es-US",
      });
    }
    if (url === "/api/v1/translation" && init?.method === "POST") {
      return Response.json({
        callId: connectingVoiceCall.callId,
        enabled: true,
        customerLanguage: "es-US",
      });
    }
    return new Response("Not Found", { status: 404 });
  });

  const roomClient = {
    getEvents: vi.fn().mockResolvedValue({
      conversationId: connectingVoiceCall.callId,
      events: [],
      latestSequence: 0,
      nextSequence: 0,
      replayComplete: true,
    }),
  } as unknown as RoomAccessClient;

  const callerHook = renderHook(() => usePairedConversation({
    authority: { controllerId: "caller_ctrl", epoch: 1 },
    call: connectingVoiceCall,
    role: "caller",
    roomClient,
  }));
  await waitFor(() => expect(callerHook.result.current.replayReady).toBe(true));
  act(() => callerHook.result.current.toggleTranslation(true));
  expect(fetchSpy).not.toHaveBeenCalled();

  const agentHook = renderHook(() => usePairedConversation({
    authority: { controllerId: "agent_ctrl", epoch: 2 },
    call: { ...connectingVoiceCall, state: "active" },
    role: "agent",
    roomClient,
  }));

  await waitFor(() => {
    expect(fetchSpy).toHaveBeenCalledWith(
      `/api/v1/translation?callId=${encodeURIComponent(connectingVoiceCall.callId)}`,
      expect.objectContaining({ method: "GET", credentials: "include" }),
    );
  });

  act(() => {
    agentHook.result.current.toggleTranslation(true);
  });
  expect(agentHook.result.current.translationActive).toBe(true);

  await waitFor(() => {
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/v1/translation",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        body: JSON.stringify({
          call_id: connectingVoiceCall.callId,
          enabled: true,
          customer_language: "es-US",
        }),
      }),
    );
  });
});
