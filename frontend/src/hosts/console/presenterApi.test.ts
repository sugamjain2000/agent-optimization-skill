import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  createPresenterAccessClient,
  getStablePresenterControllerId,
  PresenterApiError,
  type PresenterAuthority,
} from "./presenterApi";

const session = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  roomGeneration: 1,
  runtimeRevision: 3,
  state: "active",
  sessionExpiresAt: "2026-08-30T00:00:00Z",
  controllerEpoch: 4,
  controllerLeaseExpiresAt: "2026-08-29T15:00:30Z",
};

const call = {
  callId: "presenter-call-0001",
  modality: "chat",
  audioTransport: "browser_microphone",
  state: "active",
  createdAt: "2026-08-29T15:00:00Z",
  updatedAt: "2026-08-29T15:00:01Z",
  acceptedAt: "2026-08-29T15:00:00Z",
  activeAt: "2026-08-29T15:00:01Z",
  endedAt: null,
  failureCode: null,
};

const event = {
  schemaVersion: "companion_event_v1",
  eventId: "presenter-event-0001",
  conversationId: call.callId,
  sequence: 1,
  occurredAt: "2026-08-29T15:00:01Z",
  kind: "message.upsert",
  payload: {
    type: "human_message",
    messageId: "presenter-message-0001",
    authorRole: "end_user",
    text: "Hello",
  },
};

describe("presenter API client", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  test("primes cookies and recovers or creates a protected presenter session", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(Response.json(session))
      .mockResolvedValueOnce(Response.json(session, { status: 201 }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });

    await client.primeBrowser();
    await client.recoverSession();
    await client.createSession();

    expect(fetchMock.mock.calls.map(([input]) => String(input))).toEqual([
      "https://demo.example/api/demo/presenter/browser",
      "https://demo.example/api/demo/presenter/session/recover",
      "https://demo.example/api/demo/presenter/session",
    ]);
    for (const [, init] of fetchMock.mock.calls) {
      expect(init?.credentials).toBe("include");
      expect(init?.cache).toBe("no-store");
      expect(new Headers(init?.headers).get("traceparent")).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
    }
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get("X-Presenter-Controller-ID"))
      .toBe("presenter-tab-0001");
  });

  test("keeps one controller identity in session storage for the lifetime of a tab", () => {
    const values = new Map<string, string>();
    const storage = {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
    };

    const first = getStablePresenterControllerId(storage);
    const second = getStablePresenterControllerId(storage);

    expect(first).toMatch(/^presenter-tab_[0-9a-f]{32}$/);
    expect(second).toBe(first);
  });

  test("uses presenter controller headers for renewal, calls, replay, and messages", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock
      .mockResolvedValueOnce(Response.json({ epoch: 5, leaseExpiresAt: "2026-08-29T15:00:30Z" }))
      .mockResolvedValueOnce(Response.json(call, { status: 201 }))
      .mockResolvedValueOnce(Response.json(call))
      .mockResolvedValueOnce(Response.json({
        conversationId: call.callId,
        events: [event],
        latestSequence: 1,
        nextSequence: 1,
        replayComplete: true,
      }))
      .mockResolvedValueOnce(Response.json(event, { status: 201 }))
      .mockResolvedValueOnce(Response.json({ ...call, state: "complete", endedAt: "2026-08-29T15:05:00Z" }))
      .mockResolvedValueOnce(Response.json({ ...call, state: "complete", endedAt: "2026-08-29T15:05:00Z" }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });
    const authority: PresenterAuthority = { controllerId: client.controllerId, epoch: 4 };

    await client.claimController(false);
    await client.startCall("chat", authority, "start-presenter-0001");
    await client.getCall(call.callId, authority);
    await client.getEvents(call.callId, authority, 0);
    await client.sendMessage(call.callId, authority, {
      messageId: "presenter-message-0001",
      authorRole: "end_user",
      text: "Hello",
      idempotencyKey: "message-presenter-0001",
      lastSequence: 0,
    });
    await client.endCall(call.callId, authority, "end-presenter-0001");
    await client.resetCall(call.callId, authority, "reset-presenter-0001");

    expect(fetchMock.mock.calls.map(([input]) => new URL(String(input)).pathname)).toEqual([
      "/api/demo/presenter/session/controller",
      "/api/demo/presenter/calls",
      `/api/demo/presenter/calls/${call.callId}`,
      `/api/demo/presenter/calls/${call.callId}/events`,
      `/api/demo/presenter/calls/${call.callId}/messages`,
      `/api/demo/presenter/calls/${call.callId}/end`,
      `/api/demo/presenter/calls/${call.callId}/reset`,
    ]);
    const mutationBodies = fetchMock.mock.calls
      .filter(([, init]) => init?.body)
      .map(([, init]) => JSON.parse(String(init?.body)));
    expect(mutationBodies).toContainEqual({ modality: "chat", idempotencyKey: "start-presenter-0001" });
    expect(mutationBodies).toContainEqual({
      messageId: "presenter-message-0001",
      authorRole: "end_user",
      text: "Hello",
      idempotencyKey: "message-presenter-0001",
      lastSequence: 0,
    });
    for (const [, init] of fetchMock.mock.calls.slice(1)) {
      const headers = new Headers(init?.headers);
      expect(headers.get("X-Presenter-Controller-ID")).toBe("presenter-tab-0001");
      expect(headers.get("X-Presenter-Controller-Epoch")).toBe("4");
      expect(headers.has("X-Pilot-Controller-ID")).toBe(false);
    }
  });

  test("sends the selected audio transport on voice start", async () => {
    const fetchMock = vi.mocked(fetch);
    const voiceCall = { ...call, modality: "voice", audioTransport: "twilio_phone" };
    fetchMock.mockResolvedValue(Response.json(voiceCall, { status: 201 }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });
    const authority: PresenterAuthority = { controllerId: client.controllerId, epoch: 4 };

    const started = await client.startCall("voice", authority, "start-presenter-0002", "twilio_phone");

    expect(started.audioTransport).toBe("twilio_phone");
    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body));
    expect(body).toEqual({
      modality: "voice",
      audioTransport: "twilio_phone",
      idempotencyKey: "start-presenter-0002",
    });
  });

  test("omits the audio transport field when none is selected", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValue(Response.json(call, { status: 201 }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });
    const authority: PresenterAuthority = { controllerId: client.controllerId, epoch: 4 };

    await client.startCall("chat", authority, "start-presenter-0003");

    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body));
    expect(body).toEqual({ modality: "chat", idempotencyKey: "start-presenter-0003" });
  });

  test("rejects a call response without a known audio transport", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock
      .mockResolvedValueOnce(Response.json({ ...call, audioTransport: "carrier_pigeon" }))
      .mockResolvedValueOnce(Response.json({ callId: call.callId, modality: "chat", state: "active" }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });
    const authority = { controllerId: client.controllerId, epoch: 4 };

    await expect(client.getCall(call.callId, authority)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
      status: 502,
    });
    await expect(client.getCall(call.callId, authority)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
      status: 502,
    });
  });

  test("returns null for no current call and rejects malformed server data", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(Response.json({ ...call, modality: "video" }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });
    const authority = { controllerId: client.controllerId, epoch: 4 };

    await expect(client.getCurrentCall(authority)).resolves.toBeNull();
    await expect(client.getCall(call.callId, authority)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
      status: 502,
    });
  });

  test("preserves safe presenter error identity without leaking unstructured bodies", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock
      .mockResolvedValueOnce(Response.json({
        error: {
          code: "PRESENTER_CONTROLLED_ELSEWHERE",
          correlationId: "abcdef0123456789abcdef0123456789",
          message: "This presenter session is controlled by another tab.",
        },
      }, { status: 409 }))
      .mockResolvedValueOnce(new Response("secret provider trace", { status: 500 }));
    const client = createPresenterAccessClient({
      controllerId: "presenter-tab-0001",
      origin: "https://demo.example",
    });

    await expect(client.claimController(false)).rejects.toEqual(expect.objectContaining({
      status: 409,
      code: "PRESENTER_CONTROLLED_ELSEWHERE",
      correlationId: "abcdef0123456789abcdef0123456789",
    }));
    try {
      await client.recoverSession();
      throw new Error("expected request to fail");
    } catch (error) {
      expect(error).toBeInstanceOf(PresenterApiError);
      expect((error as Error).message).not.toContain("provider trace");
    }
  });
});
