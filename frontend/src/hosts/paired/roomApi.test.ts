import { afterEach, expect, test, vi } from "vitest";

import { createRoomAccessClient, RoomApiError } from "./roomApi";

afterEach(() => vi.restoreAllMocks());

const publicAccess = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  runtimeRevision: 1,
  callerStatus: { occupancy: "open", tabState: "none", releaseAt: null },
  agentStatus: { occupancy: "open", tabState: "none", releaseAt: null },
} as const;

const session = {
  tenantSlug: "demo-tenant",
  role: "caller",
  instance: { slug: "demo-room", generation: 1, callerClaimed: true, agentClaimed: false },
  state: "active",
  runtimeRevision: 1,
  activeCallId: null,
  controller: {
    controlledByThisTab: true,
    epoch: 3,
    leaseExpiresAt: "2026-08-29T12:00:30Z",
  },
} as const;

test("creates a fresh safe controller identity for each tab client", () => {
  const first = createRoomAccessClient();
  const second = createRoomAccessClient();

  expect(first.controllerId).toMatch(/^tab_[A-Za-z0-9._:-]{8,}$/);
  expect(second.controllerId).not.toBe(first.controllerId);
});

test("uses same-origin cookies and exact controller authority on every private request", async () => {
  const fetchMock = vi
    .spyOn(window, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify(publicAccess), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(session), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ epoch: 4, leaseExpiresAt: "2026-08-29T12:01:00Z" }), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ epoch: 5, leaseExpiresAt: "2026-08-29T12:01:00Z" }), { status: 200 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });

  await client.getPublicAccess();
  await client.getCurrentSession();
  const controller = await client.claimController(true);
  await client.releaseController({ controllerId: client.controllerId, epoch: controller.epoch });
  await client.leaveSession({ controllerId: client.controllerId, epoch: controller.epoch });

  expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/tenants/demo-tenant/public");
  expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ credentials: "same-origin", cache: "no-store" });
  const publicHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
  expect(publicHeaders.get("traceparent")).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
  expect(publicHeaders.get("X-Correlation-ID")).toBe(publicHeaders.get("traceparent")?.slice(3, 35));
  expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get("X-Pilot-Controller-ID")).toBe("tab_controller_1234");
  expect(fetchMock.mock.calls[2]?.[0]).toBe("/api/v1/session/controller");
  expect(JSON.parse(String(fetchMock.mock.calls[2]?.[1]?.body))).toEqual({ controllerId: "tab_controller_1234", takeOver: true });
  expect(fetchMock.mock.calls[3]?.[1]?.keepalive).toBe(true);
  expect(new Headers(fetchMock.mock.calls[3]?.[1]?.headers)).toMatchObject(expect.any(Headers));
  expect(new Headers(fetchMock.mock.calls[3]?.[1]?.headers).get("X-Pilot-Controller-Epoch")).toBe("4");
  expect(new Headers(fetchMock.mock.calls[4]?.[1]?.headers).get("X-Pilot-Controller-Epoch")).toBe("4");
  expect(fetchMock.mock.calls.every(([, init]) => init?.credentials === "same-origin")).toBe(true);
});

test("keeps one stable join identity and validates the untrusted response", async () => {
  const fetchMock = vi.spyOn(window, "fetch").mockResolvedValue(new Response(JSON.stringify(session), { status: 201 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });

  await client.join("caller", publicAccess, "join_action_1234");

  expect(fetchMock).toHaveBeenCalledOnce();
  expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/sessions");
  expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("Idempotency-Key")).toBe("join_action_1234");
  expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))).toEqual({
    tenantSlug: "demo-tenant",
    instanceSlug: "demo-room",
    role: "caller",
    controllerId: "tab_controller_1234",
  });
});

test("turns typed server errors and malformed success bodies into safe failures", async () => {
  vi.spyOn(window, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "SESSION_CONTROLLED_ELSEWHERE", correlationId: "corr_12345678", message: "This session is already controlled by another tab." } }), { status: 409 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ tenantSlug: "demo-tenant", roomSlug: "demo-room" }), { status: 200 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });

  await expect(client.claimController(false)).rejects.toMatchObject({
    name: "RoomApiError",
    status: 409,
    code: "SESSION_CONTROLLED_ELSEWHERE",
  });
  await expect(client.getPublicAccess()).rejects.toEqual(expect.any(RoomApiError));
  await expect(client.getPublicAccess()).rejects.toMatchObject({ code: "NETWORK_UNAVAILABLE" });
});

test("discovers only the signed Agent's reserved offer and treats 204 as no offer", async () => {
  const offeredCall = {
    callId: "call_12345678",
    modality: "chat",
    state: "offering",
    offerExpiresAt: "2026-08-29T12:00:30Z",
    createdAt: "2026-08-29T12:00:00Z",
    updatedAt: "2026-08-29T12:00:00Z",
    acceptedAt: null,
    activeAt: null,
    endedAt: null,
    failureCode: null,
  } as const;
  const fetchMock = vi.spyOn(window, "fetch")
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(offeredCall), { status: 200 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });
  const authority = { controllerId: client.controllerId, epoch: 7 };

  await expect(client.getCurrentOffer(authority)).resolves.toBeNull();
  await expect(client.getCurrentOffer(authority)).resolves.toEqual(offeredCall);

  expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/agent/offer",
    "/api/v1/agent/offer",
  ]);
  for (const [, init] of fetchMock.mock.calls) {
    expect(init).toMatchObject({ method: "GET", credentials: "same-origin", cache: "no-store" });
    expect(new Headers(init?.headers).get("X-Pilot-Controller-ID")).toBe("tab_controller_1234");
    expect(new Headers(init?.headers).get("X-Pilot-Controller-Epoch")).toBe("7");
  }
});

test("sends role-free call mutations with stable browser identities and the current cursor", async () => {
  const activeCall = {
    callId: "call_12345678",
    modality: "chat",
    state: "active",
    offerExpiresAt: "2026-08-29T12:00:30Z",
    createdAt: "2026-08-29T12:00:00Z",
    updatedAt: "2026-08-29T12:00:05Z",
    acceptedAt: "2026-08-29T12:00:03Z",
    activeAt: "2026-08-29T12:00:05Z",
    endedAt: null,
    failureCode: null,
  } as const;
  const humanEvent = {
    schemaVersion: "companion_event_v1",
    eventId: "event_12345678",
    conversationId: "call_12345678",
    sequence: 9,
    occurredAt: "2026-08-29T12:00:06Z",
    kind: "message.upsert",
    payload: { type: "human_message", messageId: "message_12345678", authorRole: "end_user", text: "Hello" },
  } as const;
  const fetchMock = vi.spyOn(window, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify(activeCall), { status: 201 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(activeCall), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(humanEvent), { status: 201 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });
  const authority = { controllerId: client.controllerId, epoch: 7 };

  await client.startCall("chat", authority, "start_action_1234");
  await client.acceptCall("call_12345678", authority, "accept_action_1234");
  await client.sendMessage("call_12345678", authority, {
    messageId: "message_12345678",
    text: "Hello",
    idempotencyKey: "message_action_1234",
    lastSequence: 8,
  });

  expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))).toEqual({
    modality: "chat",
    idempotencyKey: "start_action_1234",
  });
  expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/v1/calls/call_12345678/accept");
  expect(JSON.parse(String(fetchMock.mock.calls[2]?.[1]?.body))).toEqual({
    messageId: "message_12345678",
    text: "Hello",
    idempotencyKey: "message_action_1234",
    lastSequence: 8,
  });
  expect(JSON.stringify(fetchMock.mock.calls.map(([, init]) => init?.body))).not.toContain("authorRole");
});

test("reads bounded role-filtered replay with exact call authority", async () => {
  const replay = {
    conversationId: "call_12345678",
    events: [{
      schemaVersion: "companion_event_v1",
      eventId: "event_12345678",
      conversationId: "call_12345678",
      sequence: 4,
      occurredAt: "2026-08-29T12:00:06Z",
      kind: "message.upsert",
      payload: { type: "human_message", messageId: "message_12345678", authorRole: "human_agent", text: "Ready" },
    }],
    latestSequence: 7,
    nextSequence: 7,
    replayComplete: true,
  };
  const fetchMock = vi.spyOn(window, "fetch").mockResolvedValue(new Response(JSON.stringify(replay), { status: 200 }));
  const client = createRoomAccessClient({ controllerId: "tab_controller_1234" });

  await expect(client.getEvents("call_12345678", { controllerId: client.controllerId, epoch: 9 }, 3, 200)).resolves.toEqual(replay);

  expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/calls/call_12345678/events?afterSequence=3&limit=200");
  expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("X-Pilot-Controller-Epoch")).toBe("9");
  expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: "GET", credentials: "same-origin", cache: "no-store" });
});

test("a controller storage key keeps one id per tab across reloads and drops a corrupt one", () => {
  window.sessionStorage.clear();
  const first = createRoomAccessClient({ controllerStorageKey: "test.controller" });
  const second = createRoomAccessClient({ controllerStorageKey: "test.controller" });
  expect(second.controllerId).toBe(first.controllerId);
  expect(window.sessionStorage.getItem("test.controller")).toBe(first.controllerId);

  window.sessionStorage.setItem("test.controller", "not a safe id!");
  const replaced = createRoomAccessClient({ controllerStorageKey: "test.controller" });
  expect(replaced.controllerId).not.toBe("not a safe id!");
  expect(replaced.controllerId).toMatch(/^tab_[A-Za-z0-9._:-]{8,}$/);
  window.sessionStorage.clear();
});

