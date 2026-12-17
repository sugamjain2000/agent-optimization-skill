import { readFileSync } from "node:fs";
import path from "node:path";

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, expect, test, vi } from "vitest";

import type { DemoCallerCharacterResponse, DemoDescriptorResponse } from "@/api/contract";

import { RoomPreview } from "./RoomPreview";
import type { RoomAccessClient } from "./roomApi";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

// The real Cymbal Health caller briefs (companion-design-library invariant
// 4: package content, never carried in host code) — read directly so this
// test never drifts from `demo-build/demo-example/03-build/front-end/callers.json`.
const callersPath = path.resolve(process.cwd(), "../demo-build/demo-example/03-build/front-end/callers.json");
const CALLER_BRIEFS = (JSON.parse(readFileSync(callersPath, "utf8")) as { characters: DemoCallerCharacterResponse[] }).characters;

const PACKAGE_RESPONSE: DemoDescriptorResponse = {
  id: "cymbal-health",
  displayName: "Cymbal Health",
  brand: {
    displayName: "Cymbal Health",
    shortName: "Cymbal Health",
    disclaimer: "Demonstration environment — no live systems connected.",
  },
  customerCard: { fields: [{ label: "Member", value: "Riley Okafor" }], activity: [] },
  examplePrompts: ["a", "b", "c"],
  callerBriefs: CALLER_BRIEFS,
  golden: "declined-card.json",
  persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
};

function mockPackageFetch(response: DemoDescriptorResponse = PACKAGE_RESPONSE): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(response) }),
  );
}

const publicAccess = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  runtimeRevision: 1,
  callerStatus: { occupancy: "open", tabState: "none", releaseAt: null },
  agentStatus: { occupancy: "open", tabState: "none", releaseAt: null },
} as const;

function session(role: "caller" | "agent", controlledByThisTab = true, epoch = 2) {
  return {
    tenantSlug: "demo-tenant",
    role,
    instance: { slug: "demo-room", generation: 1, callerClaimed: role === "caller", agentClaimed: role === "agent" },
    state: "active" as const,
    runtimeRevision: 1,
    activeCallId: null,
    controller: { controlledByThisTab, epoch, leaseExpiresAt: "2026-08-29T12:00:30Z" },
  };
}

function liveClient(overrides: Partial<RoomAccessClient> = {}): RoomAccessClient {
  return {
    controllerId: "tab_controller_1234",
    getPublicAccess: vi.fn().mockResolvedValue(publicAccess),
    getCurrentSession: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 404, code: "SESSION_REQUIRED", message: "Join the room." }),
    recoverSession: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 404, code: "SESSION_REQUIRED", message: "Join the room." }),
    join: vi.fn(),
    claimController: vi.fn(),
    releaseController: vi.fn().mockResolvedValue({ epoch: 3, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    leaveSession: vi.fn().mockResolvedValue(undefined),
    setPresence: vi.fn(),
    heartbeatPresence: vi.fn(),
    getCurrentOffer: vi.fn().mockResolvedValue(null),
    startCall: vi.fn(),
    acceptCall: vi.fn(),
    declineCall: vi.fn(),
    endCall: vi.fn(),
    resetCall: vi.fn(),
    getCall: vi.fn(),
    getEvents: vi.fn(),
    sendMessage: vi.fn(),
    ...overrides,
  };
}

test("one room offers two roles without a character or instance picker", () => {
  render(<RoomPreview />);
  expect(screen.getByRole("heading", { name: "Gemini Enterprise for Customer Experience: Agent Assist" })).toBeVisible();
  expect(screen.getByText("Delivers an intelligent AI companion directly into a conversation — combining real-time transcription, next-best guidance and automated summaries directly to the end user. So agents spend less time searching and more time connecting with customers.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Join as Agent" })).toBeEnabled();
  expect(screen.queryByLabelText("Character")).not.toBeInTheDocument();
  expect(screen.getByText("Offline preview")).toBeVisible();
  expect(screen.getByRole("heading", { name: "Guidance in the moment" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "Answers on demand" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "A faster wrap-up" })).toBeVisible();
  expect(screen.getByText("Preview controls").closest("details")).not.toHaveAttribute("open");
  expect(screen.queryByText(/UI rehearsal only/)).not.toBeInTheDocument();
});

test("caller chooses a character then a scenario, and changing character clears the old brief", async () => {
  const fetchSpy = vi.spyOn(window, "fetch").mockResolvedValue({
    ok: true,
    json: () => Promise.resolve(PACKAGE_RESPONSE),
  } as Response);
  render(<RoomPreview initialFixture="agent-ready" />);
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  expect(screen.getByRole("heading", { name: "Who are you calling as?" })).toBeVisible();
  expect(await screen.findByText(/Make up a caller and a reason for calling/)).toBeVisible();
  fireEvent.change(screen.getByLabelText("Character"), { target: { value: "riley" } });
  expect(screen.getByLabelText("Scenario")).toHaveValue("declined-card");
  expect(screen.getByText("My card got declined at the pharmacy and I don't know why.")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Scenario"), { target: { value: "card-status-reissue" } });
  expect(screen.getByText("Is my card active? I never got it in the mail.")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Character"), { target: { value: "casey" } });
  expect(screen.getByLabelText("Scenario")).toHaveValue("suspension-fraud");
  expect(screen.queryByText(/Is my card active/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Start voice call" })).toBeDisabled();
  // The nav bar always reads the selected package's public descriptor
  // (companion-design-library L2) regardless of fixture/live mode — that
  // call is expected; the fixture preview itself still fetches nothing else.
  expect(fetchSpy.mock.calls.filter(([url]) => url !== "/api/v1/demo")).toHaveLength(0);
});

test("the picker shows the package's characters once the package loads", async () => {
  mockPackageFetch();
  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  const characterSelect = await screen.findByLabelText("Character");
  const options = within(characterSelect).getAllByRole("option").map(option => option.textContent);
  expect(options).toEqual(["Open call — improvise", "Riley Okafor", "Casey Whitfield"]);
});

test("caller sees waiting versus ready from a fixture, never a fake live call", () => {
  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  expect(screen.getByRole("status")).toHaveTextContent("Waiting for an Agent");
  fireEvent.change(screen.getByLabelText("Preview state"), { target: { value: "agent-ready" } });
  expect(screen.getByRole("status")).toHaveTextContent("Agent is ready");
  expect(screen.getByRole("button", { name: "Start voice call" })).toBeDisabled();
});

test("agent can preview availability without seeing the caller's private script", () => {
  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Join as Agent" }));
  expect(screen.getByRole("status")).toHaveTextContent("You are offline");
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  expect(screen.getByRole("status")).toHaveTextContent("Waiting for a Caller");
  expect(screen.queryByRole("combobox", { name: "Character" })).not.toBeInTheDocument();
  expect(screen.queryByText("Your goal")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Preview Agent cockpit" })).toHaveAttribute("href", "/demo.html");
  fireEvent.click(screen.getByRole("button", { name: "Go offline" }));
  expect(screen.getByRole("status")).toHaveTextContent("You are offline");
});

test.each([
  ["caller-taken", true, false],
  ["agent-taken", false, true],
  ["busy", true, true],
  ["unavailable", true, true],
  ["tab-conflict", true, true],
] as const)("%s fixture gates the correct seat", (fixture, callerDisabled, agentDisabled) => {
  render(<RoomPreview initialFixture={fixture} />);
  const caller = screen.getByRole("button", { name: "Join as Caller" });
  const agent = screen.getByRole("button", { name: "Join as Agent" });
  expect(caller).toHaveProperty("disabled", callerDisabled);
  expect(agent).toHaveProperty("disabled", agentDisabled);
});

test("leaving and switching roles discards the private caller selection", async () => {
  mockPackageFetch();
  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  fireEvent.change(await screen.findByLabelText("Character"), { target: { value: "riley" } });
  fireEvent.click(screen.getByRole("button", { name: "Leave preview room" }));
  fireEvent.click(screen.getByRole("button", { name: "Join as Agent" }));
  expect(screen.queryByText(/My card got declined/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Leave preview room" }));
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  expect(await screen.findByLabelText("Character")).toHaveValue("open");
});

test("two catalog specimens do not share IDs or selection state", async () => {
  mockPackageFetch();
  render(<><section aria-label="First specimen"><RoomPreview /></section><section aria-label="Second specimen"><RoomPreview /></section></>);
  const first = within(screen.getByRole("region", { name: "First specimen" }));
  const second = within(screen.getByRole("region", { name: "Second specimen" }));
  fireEvent.click(first.getByRole("button", { name: "Join as Caller" }));
  fireEvent.click(second.getByRole("button", { name: "Join as Caller" }));
  fireEvent.change(await first.findByLabelText("Character"), { target: { value: "casey" } });
  expect(second.getByLabelText("Character")).toHaveValue("open");
  const ids = Array.from(document.querySelectorAll("[id]")).map(element => element.id);
  expect(new Set(ids).size).toBe(ids.length);
});

test("live lobby loads signed room status and joins the Caller with server authority", async () => {
  const client = liveClient({ join: vi.fn().mockResolvedValue(session("caller")) });
  render(<RoomPreview mode="live" client={client} />);

  expect(screen.getByText("Connecting")).toBeVisible();
  expect(await screen.findByText("Signed room")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));

  expect(await screen.findByRole("heading", { name: "Who are you calling as?" })).toBeVisible();
  expect(client.join).toHaveBeenCalledWith("caller", publicAccess, expect.stringMatching(/^join_/));
  expect(screen.getByText("Caller seat")).toBeVisible();
  expect(screen.getByText("Signed room access is connected. Voice controls are not available in this lobby.")).toBeVisible();
});

test("a single-player surface closes both paired seats on the live room", async () => {
  window.localStorage.setItem("gecx.surface.seating", "single-player");
  const client = liveClient();
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByText("Signed room")).toBeVisible();
  expect(screen.getByText(
    "This deployment composes a single-player surface — one presenter plays both roles.",
  )).toBeVisible();
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Join as Agent" })).toBeDisabled();
  expect(client.join).not.toHaveBeenCalled();
});

test("a single-player surface leaves fixture previews explorable", () => {
  window.localStorage.setItem("gecx.surface.seating", "single-player");
  render(<RoomPreview />);
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Join as Agent" })).toBeEnabled();
});

test("StrictMode effect replay still completes signed-room bootstrap", async () => {
  const client = liveClient();
  render(<StrictMode><RoomPreview mode="live" client={client} /></StrictMode>);

  expect(await screen.findByText("Signed room")).toBeVisible();
  expect(client.getPublicAccess).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();
});

test("retries an ambiguous join with the same mutation identity", async () => {
  const join = vi.fn()
    .mockRejectedValueOnce({ name: "RoomApiError", status: 0, code: "NETWORK_UNAVAILABLE", message: "The response was lost." })
    .mockResolvedValueOnce(session("caller"));
  const client = liveClient({ join });
  render(<RoomPreview mode="live" client={client} />);
  expect(await screen.findByText("Signed room")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The response was lost.");
  fireEvent.click(screen.getByRole("button", { name: "Join as Caller" }));

  expect(await screen.findByText("Caller seat")).toBeVisible();
  expect(join).toHaveBeenCalledTimes(2);
  expect(join.mock.calls[1]?.[2]).toBe(join.mock.calls[0]?.[2]);
});

test("restores the signed browser session but requires explicit tab takeover", async () => {
  const recovered = session("agent", false);
  const owned = session("agent", true, 3);
  const client = liveClient({
    recoverSession: vi.fn().mockResolvedValue(recovered),
    // Another live tab holds the lease: the load-time reclaim (no take-over)
    // is refused, so only an explicit take-over gets the seat back.
    claimController: vi.fn()
      .mockRejectedValueOnce({ name: "RoomApiError", status: 409, code: "SESSION_CONTROLLED_ELSEWHERE", message: "This session is already controlled by another tab." })
      .mockResolvedValue({ epoch: 3, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    getCurrentSession: vi.fn()
      .mockRejectedValueOnce({ name: "RoomApiError", status: 404, code: "SESSION_REQUIRED", message: "Join the room." })
      .mockResolvedValue(owned),
  });
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByText("Another tab controls this seat")).toBeVisible();
  expect(client.claimController).toHaveBeenCalledWith(false);
  fireEvent.click(screen.getByRole("button", { name: "Take over this session" }));

  expect(client.claimController).toHaveBeenCalledWith(true);
  expect(await screen.findByText("Agent seat")).toBeVisible();
  expect(screen.getByRole("button", { name: "Go available" })).toBeEnabled();
});

test("Agent presence is server-backed, renewed, and can go offline", async () => {
  vi.useFakeTimers();
  const client = liveClient({
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("agent"))
      .mockResolvedValue(session("agent", true, 7)),
    setPresence: vi.fn()
      .mockResolvedValueOnce({ state: "available", availableSince: "2026-08-29T12:00:00Z", leaseExpiresAt: "2026-08-29T12:00:45Z" })
      .mockResolvedValueOnce({ state: "offline", availableSince: null, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    heartbeatPresence: vi.fn().mockResolvedValue({ state: "available", availableSince: "2026-08-29T12:00:00Z", leaseExpiresAt: "2026-08-29T12:01:00Z" }),
    claimController: vi.fn().mockResolvedValue({ epoch: 7, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("status")).toHaveTextContent("Waiting for a Caller");

  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(client.claimController).toHaveBeenCalledWith(false);
  expect(client.heartbeatPresence).toHaveBeenCalledWith({ controllerId: client.controllerId, epoch: 7 });

  fireEvent.click(screen.getByRole("button", { name: "Go offline" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("status")).toHaveTextContent("You are offline");
  vi.useRealTimers();
});

test("REQ-G7: an offer poll that finds nothing while presence is stuck reserved runs one catch-up heartbeat", async () => {
  vi.useFakeTimers();
  const client = liveClient({
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("agent"))
      .mockResolvedValue(session("agent", true, 7)),
    setPresence: vi.fn().mockResolvedValueOnce({
      state: "reserved",
      availableSince: null,
      leaseExpiresAt: "2026-08-29T12:00:45Z",
    }),
    heartbeatPresence: vi.fn().mockResolvedValueOnce({
      state: "available",
      availableSince: "2026-08-29T12:00:50Z",
      leaseExpiresAt: "2026-08-29T12:01:35Z",
    }),
    getCurrentOffer: vi.fn().mockResolvedValue(null),
    claimController: vi.fn().mockResolvedValue({ epoch: 7, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });

  // The offer that reserved presence already resolved server-side, but this
  // tab's last known presence is still the stale "reserved" from before —
  // exactly the gap REQ-G7 closes.
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("status")).toHaveTextContent("Call waiting");
  expect(client.heartbeatPresence).not.toHaveBeenCalled();

  await act(async () => vi.advanceTimersByTimeAsync(2_000));
  expect(client.heartbeatPresence).toHaveBeenCalledTimes(1);
  expect(client.heartbeatPresence).toHaveBeenCalledWith({ controllerId: client.controllerId, epoch: 2 });
  expect(screen.getByRole("status")).toHaveTextContent("Waiting for a Caller");

  // Presence now reflects "available", so the next null offer poll must not
  // fire a second catch-up heartbeat.
  await act(async () => vi.advanceTimersByTimeAsync(2_000));
  expect(client.heartbeatPresence).toHaveBeenCalledTimes(1);
  vi.useRealTimers();
});

test("REQ-G7: the presence heartbeat keeps running while the seat is reserved by an offer", async () => {
  vi.useFakeTimers();
  const client = liveClient({
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("agent"))
      .mockResolvedValue(session("agent", true, 7)),
    setPresence: vi.fn().mockResolvedValueOnce({
      state: "reserved",
      availableSince: null,
      leaseExpiresAt: "2026-08-29T12:00:45Z",
    }),
    heartbeatPresence: vi.fn().mockResolvedValue({
      state: "reserved",
      availableSince: null,
      leaseExpiresAt: "2026-08-29T12:01:35Z",
    }),
    // Nothing is offered until the seat goes available; from then on the offer
    // stays live, so the poll never triggers a catch-up and any heartbeat here
    // is the periodic one.
    getCurrentOffer: vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce(null).mockResolvedValue({
      callId: "call-offer-1",
      state: "offering",
      modality: "chat",
      mediaReadinessState: "not_required",
    }),
    claimController: vi.fn().mockResolvedValue({ epoch: 7, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(client.heartbeatPresence).not.toHaveBeenCalled();

  // The offer poll may add one catch-up beat before the offer is visible; the
  // periodic beat has to keep adding to the count on every 15s tick after that.
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  const afterFirstTick = vi.mocked(client.heartbeatPresence).mock.calls.length;
  expect(afterFirstTick).toBeGreaterThanOrEqual(1);
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(vi.mocked(client.heartbeatPresence).mock.calls.length).toBeGreaterThanOrEqual(afterFirstTick + 1);
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(vi.mocked(client.heartbeatPresence).mock.calls.length).toBeGreaterThanOrEqual(afterFirstTick + 2);
  vi.useRealTimers();
});

test("agent offer poll's catch-up heartbeat sees the offline 409 and clears presence", async () => {
  vi.useFakeTimers();
  const client = liveClient({
    getCurrentSession: vi.fn()
      .mockResolvedValueOnce(session("agent"))
      .mockResolvedValue(session("agent", true, 7)),
    setPresence: vi.fn().mockResolvedValueOnce({
      state: "reserved",
      availableSince: null,
      leaseExpiresAt: "2026-08-29T12:00:45Z",
    }),
    heartbeatPresence: vi.fn().mockRejectedValueOnce({
      name: "RoomApiError",
      status: 409,
      code: "AGENT_UNAVAILABLE",
      message: "Set Agent availability first.",
    }),
    getCurrentOffer: vi.fn().mockResolvedValue(null),
    claimController: vi.fn().mockResolvedValue({ epoch: 7, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  await act(async () => {
    for (let index = 0; index < 3; index += 1) await Promise.resolve();
  });
  expect(screen.getByRole("status")).toHaveTextContent("Call waiting");

  await act(async () => vi.advanceTimersByTimeAsync(2_000));
  expect(client.heartbeatPresence).toHaveBeenCalledTimes(1);
  // The 409 clears presence to null; with no known presence the seat reads
  // as unset rather than falsely reporting "available".
  expect(screen.getByRole("status")).toHaveTextContent("Availability not set");
  vi.useRealTimers();
});

test("regaining tab visibility or focus renews the controller lease immediately", async () => {
  vi.useFakeTimers();
  const client = liveClient({
    getCurrentSession: vi.fn().mockResolvedValue(session("caller")),
    claimController: vi.fn().mockResolvedValue({ epoch: 9, leaseExpiresAt: "2026-08-29T12:01:00Z" }),
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });
  expect(client.claimController).not.toHaveBeenCalled();

  await act(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
    await Promise.resolve();
  });
  expect(client.claimController).toHaveBeenCalledTimes(1);

  await act(async () => {
    window.dispatchEvent(new Event("focus"));
    await Promise.resolve();
  });
  expect(client.claimController).toHaveBeenCalledTimes(2);

  vi.useRealTimers();
});

test("does not stack controller renewals while one request is still pending", async () => {
  vi.useFakeTimers();
  let finishRenewal: ((value: { epoch: number; leaseExpiresAt: string }) => void) | undefined;
  const claimController = vi.fn(() => new Promise<{ epoch: number; leaseExpiresAt: string }>(resolve => {
    finishRenewal = resolve;
  }));
  const client = liveClient({
    getCurrentSession: vi.fn().mockResolvedValue(session("caller")),
    claimController,
  });
  render(<RoomPreview mode="live" client={client} />);
  await act(async () => {
    for (let index = 0; index < 6; index += 1) await Promise.resolve();
  });

  await act(async () => vi.advanceTimersByTimeAsync(45_000));
  expect(claimController).toHaveBeenCalledTimes(1);

  finishRenewal?.({ epoch: 2, leaseExpiresAt: "2026-08-29T12:01:00Z" });
  await act(async () => Promise.resolve());
});

test("retries an ambiguous presence change with the same mutation identity", async () => {
  const setPresence = vi.fn()
    .mockRejectedValueOnce({ name: "RoomApiError", status: 503, code: "DEPENDENCY_UNAVAILABLE", message: "Availability is uncertain." })
    .mockResolvedValueOnce({ state: "available", availableSince: "2026-08-29T12:00:00Z", leaseExpiresAt: "2026-08-29T12:00:45Z" });
  const client = liveClient({ getCurrentSession: vi.fn().mockResolvedValue(session("agent")), setPresence });
  render(<RoomPreview mode="live" client={client} />);
  expect(await screen.findByRole("button", { name: "Go available" })).toBeEnabled();

  fireEvent.click(screen.getByRole("button", { name: "Go available" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Availability is uncertain.");
  fireEvent.click(screen.getByRole("button", { name: "Go available" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Waiting for a Caller");
  expect(setPresence.mock.calls[1]?.[2]).toBe(setPresence.mock.calls[0]?.[2]);
});

test("leaves through the backend and returns to refreshed room status", async () => {
  const client = liveClient({ getCurrentSession: vi.fn().mockResolvedValue(session("caller")) });
  render(<RoomPreview mode="live" client={client} />);
  expect(await screen.findByText("Caller seat")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Leave room" }));

  await waitFor(() => expect(client.leaveSession).toHaveBeenCalledWith({ controllerId: client.controllerId, epoch: 2 }));
  expect(await screen.findByRole("button", { name: "Join as Caller" })).toBeEnabled();
});

test("best-effort page teardown releases only this tab controller", async () => {
  const client = liveClient({ getCurrentSession: vi.fn().mockResolvedValue(session("caller")) });
  render(<RoomPreview mode="live" client={client} />);
  expect(await screen.findByText("Caller seat")).toBeVisible();

  window.dispatchEvent(new Event("pagehide"));

  expect(client.releaseController).toHaveBeenCalledWith({ controllerId: client.controllerId, epoch: 2 });
  expect(client.leaveSession).not.toHaveBeenCalled();
});

test("reads an assigned call with the current controller and mounts the Caller text surface", async () => {
  const assigned = { ...session("caller"), activeCallId: "call_12345678" };
  const call = {
    callId: "call_12345678",
    modality: "chat" as const,
    state: "active" as const,
    offerExpiresAt: "2026-08-29T12:00:30Z",
    createdAt: "2026-08-29T12:00:00Z",
    updatedAt: "2026-08-29T12:00:10Z",
    acceptedAt: "2026-08-29T12:00:05Z",
    activeAt: "2026-08-29T12:00:10Z",
    endedAt: null,
    failureCode: null,
  };
  const client = liveClient({
    getCurrentSession: vi.fn().mockResolvedValue(assigned),
    getCall: vi.fn().mockResolvedValue(call),
    getEvents: vi.fn().mockResolvedValue({ conversationId: call.callId, events: [], latestSequence: 0, nextSequence: 0, replayComplete: true }),
  });
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByLabelText("Caller message")).toBeEnabled();
  expect(client.getCall).toHaveBeenCalledWith("call_12345678", { controllerId: client.controllerId, epoch: 2 });
  expect(screen.queryByLabelText("Agent message")).not.toBeInTheDocument();
});

test("keeps an assigned-call read failure visible instead of inventing call state", async () => {
  const assigned = { ...session("caller"), activeCallId: "call_12345678" };
  const client = liveClient({
    getCurrentSession: vi.fn().mockResolvedValue(assigned),
    getCall: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 503, code: "CALL_UNAVAILABLE", message: "Call status is unavailable." }),
  });
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Call status is unavailable.");
  expect(screen.getByRole("status")).not.toHaveTextContent("Call active");
});

test("an expired session falls back to an honest rejoin state", async () => {
  const expired = { name: "RoomApiError", status: 401, code: "SESSION_EXPIRED", message: "This participant session has ended." };
  const client = liveClient({
    getCurrentSession: vi.fn().mockRejectedValue(expired),
    recoverSession: vi.fn().mockRejectedValue(expired),
  });
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Your previous session ended. Join the room again.");
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();
});

test("keeps joining disabled when signed room status cannot be verified", async () => {
  const client = liveClient({ getPublicAccess: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 503, code: "DEPENDENCY_UNAVAILABLE", message: "Room status is unavailable." }) });
  render(<RoomPreview mode="live" client={client} />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Room status is unavailable.");
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
});

test("the waiting room shows the selected package's brand once it loads", async () => {
  const packageResponse: DemoDescriptorResponse = {
    id: "cymbal-health",
    displayName: "Cymbal Health",
    brand: {
      displayName: "Cymbal Health",
      shortName: "Cymbal Health",
      disclaimer: "Synthetic demonstration data — no live systems connected.",
    },
    customerCard: { fields: [{ label: "Member", value: "Riley Okafor" }], activity: [] },
    examplePrompts: ["a", "b", "c"],
    callerBriefs: CALLER_BRIEFS,
    golden: "declined-card.json",
    persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(packageResponse) }),
  );

  render(<RoomPreview />);

  expect(await screen.findByText("· Cymbal Health")).toBeVisible();
});

test("saving surface settings in Backplane updates localStorage and immediately updates the live lobby screen", async () => {
  const client = liveClient();
  render(<RoomPreview mode="live" client={client} />);
  expect(await screen.findByText("Signed room")).toBeVisible();
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();

  fireEvent.click(screen.getByRole("button", { name: "Backplane" }));
  expect(screen.getByRole("region", { name: "Operator Backplane" })).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Solo Presenter (Single Browser / Both Roles)" }));
  fireEvent.click(screen.getByRole("button", { name: "Google UI Modules (gstatic web components)" }));
  fireEvent.click(screen.getByRole("button", { name: "Save & Apply to Lobby" }));

  expect(window.localStorage.getItem("gecx.surface.seating")).toBe("single-player");
  expect(window.localStorage.getItem("gecx.companion-ui")).toBe("uim");
  expect(screen.getByText("This deployment composes a single-player surface — one presenter plays both roles.")).toBeVisible();
  expect(screen.getByRole("link", { name: "Open Solo Presenter Console" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeDisabled();
});

test("Backplane Call History & Gemini QA Judge tab loads archived calls and runs on-demand Gemini evaluation", async () => {
  const archivedCall = {
    call_id: "call_qa_001",
    started_at: "2026-09-24T10:00:00Z",
    ended_at: "2026-09-24T10:05:00Z",
    modality: "voice" as const,
    seating: "paired" as const,
    transcript: [
      { speaker: "CALLER" as const, text: "My HSA card was declined at the pharmacy." },
      { speaker: "AGENT" as const, text: "I can help check your card status right away." },
    ],
    companion_guidances: [{ id: "g1", title: "Card Decline SOP" }],
    tool_calls: [{ id: "tc1", name: "get_member_record" }],
    evaluation: null,
  };
  const evaluatedCall = {
    ...archivedCall,
    evaluation: {
      overall_score: 5,
      guidance_relevance_score: 5,
      grounding_faithfulness_score: 5,
      tool_accuracy_score: 5,
      passed: true,
      summary_rationale: "Agent followed the Card Decline SOP accurately and verified member identity.",
      findings: [
        {
          category: "agent_adherence" as const,
          severity: "pass" as const,
          observation: "Promptly checked member record before advising next steps.",
        },
      ],
      model: "gemini-3.8-flash",
    },
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/api/v1/call-archives") && (!init?.method || init.method === "GET")) {
      return { ok: true, json: async () => ({ calls: [archivedCall] }) } as Response;
    }
    if (url.endsWith("/api/v1/call-archives/call_qa_001/evaluate") && init?.method === "POST") {
      return { ok: true, json: async () => evaluatedCall } as Response;
    }
    return { ok: true, json: async () => PACKAGE_RESPONSE } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Backplane" }));
  fireEvent.click(screen.getByRole("tab", { name: "Call History & Gemini QA Judge" }));

  expect((await screen.findAllByText("call_qa_001"))[0]).toBeVisible();
  expect(screen.getByText("My HSA card was declined at the pharmacy.")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Run Gemini QA Judge" }));

  expect(await screen.findByText("Agent followed the Card Decline SOP accurately and verified member identity.")).toBeVisible();
  expect(screen.getByText("PASSED")).toBeVisible();
  expect(screen.getByText("Promptly checked member record before advising next steps.")).toBeVisible();
});

test("caller tenant role hides Backplane and Agent seat while Agent seat exposes Invite a Caller", async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/api/v1/tenant/caller-invite") && init?.method === "POST") {
      return {
        ok: true,
        json: async () => ({
          invite_url: "/invite/caller-token-123",
          expires_at: "2026-10-14T00:00:00Z",
        }),
      } as Response;
    }
    return { ok: true, json: async () => PACKAGE_RESPONSE } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);

  const { unmount } = render(
    <RoomPreview initialTenantUser={{ email: "caller@customer.example.com", role: "caller" }} />,
  );
  expect(screen.queryByRole("button", { name: "Backplane" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Join as Agent" })).toBeNull();
  expect(screen.getByRole("button", { name: "Join as Caller" })).toBeEnabled();
  unmount();

  render(
    <RoomPreview
      initialRole="agent"
      initialTenantUser={{ email: "agent@customer.example.com", role: "agent" }}
    />,
  );
  fireEvent.change(screen.getByLabelText("Caller Email"), {
    target: { value: "stakeholder@customer.example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Invite a Caller" }));
  expect(await screen.findByText("/invite/caller-token-123")).toBeVisible();
});

test("Backplane People & Invites tab and Companion Binding & Readiness (A1-A10) work end-to-end", async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/api/v1/backplane/companion-binding/resolve") && init?.method === "POST") {
      return {
        ok: true,
        json: async () => ({
          status: "resolved",
          companion_agent_name: "projects/cymbal-demo/locations/global/companionAgents/bank-agent",
          conversation_profile: "projects/cymbal-demo/locations/global/conversationProfiles/bank-profile",
          message: "Auto-discovered matching Conversation Profile.",
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/backplane/readiness") && init?.method === "POST") {
      return {
        ok: true,
        json: async () => ({
          ready: true,
          checks: [
            { id: "A1", label: "Conversation Profile Configured", status: "pass", passed: true, detail: "Profile configured." },
            { id: "A6", label: "Skill Trigger Event", status: "pass", passed: true, detail: "END_OF_UTTERANCE" },
          ],
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/tenant/people") && (!init?.method || init.method === "GET")) {
      return {
        ok: true,
        json: async () => ({
          tenant_id: "pilot",
          tenant_name: "Pilot",
          people: {
            "admin@customer.example.com": {
              email: "admin@customer.example.com",
              role: "admin",
              added_by: "bootstrap",
              added_at: "2026-10-06T00:00:00Z",
            },
          },
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/tenant/people") && init?.method === "POST") {
      return {
        ok: true,
        json: async () => ({
          roster: {
            tenant_id: "pilot",
            tenant_name: "Pilot",
            people: {
              "admin@customer.example.com": {
                email: "admin@customer.example.com",
                role: "admin",
                added_by: "bootstrap",
                added_at: "2026-10-06T00:00:00Z",
              },
              "newcaller@customer.example.com": {
                email: "newcaller@customer.example.com",
                role: "caller",
                added_by: "admin@customer.example.com",
                added_at: "2026-10-07T00:00:00Z",
              },
            },
          },
          invite_url: "/invite/newcaller-hmac-token",
        }),
      } as Response;
    }
    return { ok: true, json: async () => PACKAGE_RESPONSE } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Backplane" }));

  fireEvent.change(screen.getByLabelText("Companion Agent Resource"), {
    target: { value: "projects/cymbal-demo/locations/global/companionAgents/bank-agent" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Auto-Discover Binding" }));
  expect(await screen.findByText("Auto-discovered matching Conversation Profile.")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Run Readiness Checks" }));
  expect(await screen.findByText("Ready (A1–A10 Passed)")).toBeVisible();
  expect(screen.getByText("A1 · Conversation Profile Configured")).toBeVisible();

  fireEvent.click(screen.getByRole("tab", { name: "People & Invites" }));
  expect(await screen.findByText("admin@customer.example.com")).toBeVisible();

  fireEvent.change(screen.getByLabelText("Email Address"), {
    target: { value: "newcaller@customer.example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Generate 7-Day Invite Link" }));
  expect(await screen.findByText("/invite/newcaller-hmac-token")).toBeVisible();
  expect(screen.getByText("newcaller@customer.example.com")).toBeVisible();
});

test("Backplane Modality Presets persist RuntimeProfileRecord and evaluate JourneyReadinessMatrix", async () => {
  const savedPayloads: Array<Record<string, unknown>> = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/api/v1/backplane/runtime-profile") && (!init?.method || init.method === "GET")) {
      return {
        ok: true,
        json: async () => ({
          version: 1,
          preset_id: "paired_co_sell",
          active_brand: "default",
          seating: "paired",
          transport: "chooser",
          composers: "agent-only",
          companion_ui: "uim",
          assist_source: "live",
          auth_mode: "open",
          warm_handoff_enabled: false,
          qa_judge_enabled: true,
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/backplane/runtime-profile") && init?.method === "PUT") {
      const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
      savedPayloads.push(body);
      return {
        ok: true,
        json: async () => ({
          version: 2,
          preset_id: body.preset_id ?? "solo_voice_dual_mic",
          active_brand: body.active_brand ?? "default",
          seating: "single-player",
          transport: "browser",
          composers: "none",
          companion_ui: "uim",
          assist_source: "live",
          auth_mode: "open",
          warm_handoff_enabled: false,
          qa_judge_enabled: true,
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/backplane/journeys/readiness") && (!init?.method || init.method === "GET")) {
      return {
        ok: true,
        json: async () => ({
          version: 1,
          journeys: [
            {
              demo_slug: "default",
              workspace_version: 1,
              journey: "desktop_voice",
              state: "unchecked",
              checked_at: 0,
              expires_at: 0,
              checks: [],
            },
          ],
        }),
      } as Response;
    }
    if (url.endsWith("/api/v1/backplane/journeys/readiness") && init?.method === "POST") {
      const body = JSON.parse(String(init.body ?? "{}")) as { journey: string; expected_version: number };
      return {
        ok: true,
        json: async () => ({
          demo_slug: "default",
          workspace_version: body.expected_version,
          journey: body.journey,
          state: body.journey === "desktop_voice" ? "ready" : "blocked",
          checked_at: 100,
          expires_at: 400,
          checks: [
            {
              key: "A1",
              label: "ConversationProfile configured",
              state: "passed",
              status: "ready",
              required: true,
              evidence_kind: "configuration",
              message: "Configured ConversationProfile.",
              next_action: "",
            },
          ],
        }),
      } as Response;
    }
    return { ok: true, json: async () => PACKAGE_RESPONSE } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RoomPreview />);
  fireEvent.click(screen.getByRole("button", { name: "Backplane" }));

  const presetBtn = await screen.findByTestId("backplane-preset-solo_voice_dual_mic");
  fireEvent.click(presetBtn);

  await waitFor(() => {
    expect(savedPayloads.length).toBeGreaterThanOrEqual(1);
  });
  expect(savedPayloads[0]?.preset_id).toBe("solo_voice_dual_mic");

  const evalBtn = screen.getByTestId("evaluate-journeys-live-btn");
  fireEvent.click(evalBtn);

  const voiceStatus = await screen.findByTestId("journey-status-desktop_voice");
  expect(voiceStatus).toHaveTextContent("READY");
});
