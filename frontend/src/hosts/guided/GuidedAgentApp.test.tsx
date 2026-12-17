import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { DemoDescriptorResponse } from "@/api/contract";

import type { GuidedDemoScript } from "../../demo-mode/recordingScript";
import type { PublicAccessResponse, RoomAccessClient, SessionResponse } from "../paired/roomApi";
import { GuidedAgentApp } from "./GuidedAgentApp";
import { guidedDemoScript } from "./testFixtures";

vi.mock("../../api/health", () => ({
  fetchHealth: vi.fn(async () => ({ status: "ok", revision: "test-rev" })),
}));

afterEach(() => {
  vi.restoreAllMocks();
});

const PACKAGE: DemoDescriptorResponse = {
  id: "cymbal-health",
  displayName: "Cymbal Health",
  brand: { displayName: "Cymbal Health", shortName: "Cymbal", disclaimer: "Synthetic demo data." },
  customerCard: { fields: [{ label: "Member", value: "Riley Okafor" }], activity: [] },
  examplePrompts: ["What is my balance?", "Why was my card declined?", "How do I file a claim?"],
  callerBriefs: [],
  persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
  golden: "declined-card.json",
};

const MINIMAL_SCRIPT: GuidedDemoScript = {
  packageId: "cymbal-health",
  golden: "declined-card",
  checkpoints: [
    {
      id: "one",
      title: "First checkpoint",
      target: { surface: "transcript" },
      events: [
        {
          schemaVersion: "companion_event_v1",
          eventId: "evt-1",
          conversationId: "conv-fixture",
          sequence: 1,
          occurredAt: "2026-09-06T00:00:00.000Z",
          kind: "conversation.state",
          payload: { type: "conversation_state", stage: "active_text", modality: "text" },
        },
        {
          schemaVersion: "companion_event_v1",
          eventId: "evt-2",
          conversationId: "conv-fixture",
          sequence: 2,
          occurredAt: "2026-09-06T00:00:01.000Z",
          kind: "message.upsert",
          payload: { type: "human_message", messageId: "msg-1", authorRole: "end_user", text: "Hello there." },
        },
      ],
    },
  ],
};

const PRIMARY_SCRIPT: GuidedDemoScript = {
  packageId: "test-primary",
  golden: "primary",
  checkpoints: [
    {
      id: "first",
      title: "Primary first checkpoint",
      target: { surface: "transcript" },
      events: [
        {
          schemaVersion: "companion_event_v1",
          eventId: "evt-primary-1",
          conversationId: "conv-primary",
          sequence: 1,
          occurredAt: "2026-09-06T00:00:00.000Z",
          kind: "message.upsert",
          payload: { type: "human_message", messageId: "msg-primary-1", authorRole: "end_user", text: "First." },
        },
      ],
    },
    {
      id: "second",
      title: "Primary second checkpoint",
      target: { surface: "transcript" },
      events: [
        {
          schemaVersion: "companion_event_v1",
          eventId: "evt-primary-2",
          conversationId: "conv-primary",
          sequence: 2,
          occurredAt: "2026-09-06T00:00:01.000Z",
          kind: "message.upsert",
          payload: { type: "human_message", messageId: "msg-primary-2", authorRole: "end_user", text: "Second." },
        },
      ],
    },
  ],
};

function mockFetchJson(routes: Record<string, unknown>) {
  return vi.spyOn(window, "fetch").mockImplementation(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    for (const [route, body] of Object.entries(routes)) {
      if (url === route || url.startsWith(route)) {
        return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      }
    }
    return new Response("not found", { status: 404 });
  });
}

test("Live is the default; explicit Demo entry replays the injected script and resets on exit", () => {
  const { container } = render(<GuidedAgentApp script={guidedDemoScript} />);
  expect(screen.getByText("Live assistance is not connected yet.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Advance demo" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("switch", { name: "Demo mode" }));
  expect(screen.getByText("Step 1 of 11")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(container.querySelector('[data-demo-current="guidance"]')).not.toBeNull();

  fireEvent.click(screen.getByRole("switch", { name: "Demo mode" }));
  fireEvent.click(screen.getByRole("switch", { name: "Demo mode" }));
  expect(screen.getByText("Step 1 of 11")).toBeVisible();
});

test("every checkpoint highlights exactly its target, locks actions, and restores Back", () => {
  const { container } = render(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" />);
  expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
  for (let i = 0; i < guidedDemoScript.checkpoints.length; i++) {
    const step = guidedDemoScript.checkpoints[i]!;
    expect(screen.getByText(`Step ${i + 1} of 11`)).toBeVisible();
    const targets = container.querySelectorAll("[data-demo-current]");
    expect(targets).toHaveLength(1);
    expect(targets[0]).toHaveAttribute("aria-current", "step");
    expect(targets[0]).toHaveAttribute("data-demo-current", step.target.surface);
    if (step.target.entityId) expect(targets[0]).toHaveAttribute("data-demo-entity", step.target.entityId);
    expect(screen.getByRole("textbox", { name: "Caller message" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Agent message" })).toBeDisabled();
    if (step.id === "gate") {
      expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
      expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    }
    if (step.id === "reissue") {
      expect(within(targets[0] as HTMLElement).getByText("order_new_card")).toBeVisible();
      expect(within(targets[0] as HTMLElement).getByText("completed")).toBeVisible();
    }
    if (step.id === "summary") {
      expect(within(targets[0] as HTMLElement).getByText("situation")).toBeVisible();
      expect(within(targets[0] as HTMLElement).getByText("customer satisfaction")).toBeVisible();
    }
    if (i < guidedDemoScript.checkpoints.length - 1) fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  }
  expect(screen.getByRole("button", { name: "Advance demo" })).toBeDisabled();
  expect(screen.getByText("Demo complete")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(container.querySelector('[data-demo-current="transcript"]')).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  fireEvent.click(screen.getByRole("button", { name: "Restart demo" }));
  expect(screen.getByText("Step 1 of 11")).toBeVisible();
}, 15_000);

test("a double click advances one build and keeps the control focused", () => {
  render(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" />);
  const next = screen.getByRole("button", { name: "Advance demo" });
  next.focus();
  fireEvent.click(next, { detail: 1 });
  fireEvent.click(next, { detail: 2 });
  expect(screen.getByText("Step 2 of 11")).toBeVisible();
  expect(next).toHaveFocus();
});

test("a pending or active real call prevents entering Demo, even through a direct link", () => {
  const { rerender } = render(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" liveCallBusy />);
  expect(screen.getByRole("switch", { name: "Demo mode" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Advance demo" })).not.toBeInTheDocument();
  rerender(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" liveCallBusy={false} />);
  expect(screen.getByRole("switch", { name: "Demo mode" })).not.toBeChecked();
});

test("a different script supplies its own step count without stale checkpoint state", () => {
  // This proves a generic mechanism (rerendering with an unrelated script
  // must not carry over the previous script's checkpoint count or
  // position), so it uses two small synthetic scripts rather than the
  // real recording — the assertion should not break every time the
  // recording's checkpoint count changes.
  const { rerender } = render(<GuidedAgentApp script={PRIMARY_SCRIPT} initialMode="demo" />);
  expect(screen.getByText("Step 1 of 2")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(screen.getByText("Step 2 of 2")).toBeVisible();

  rerender(<GuidedAgentApp script={MINIMAL_SCRIPT} initialMode="demo" />);
  expect(screen.getByText("Step 1 of 1")).toBeVisible();
  expect(screen.getByRole("heading", { name: "First checkpoint" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Advance demo" })).toBeDisabled();
});

test("Go live mounts the paired agent seat and Back to walkthrough resumes the same checkpoint", async () => {
  const publicAccess: PublicAccessResponse = {
    tenantSlug: "gecx",
    roomSlug: "main-room",
    runtimeRevision: 1,
    callerStatus: { occupancy: "open", tabState: "none", releaseAt: null },
    agentStatus: { occupancy: "open", tabState: "none", releaseAt: null },
  };
  const agentSession: SessionResponse = {
    tenantSlug: "gecx",
    role: "agent",
    instance: { slug: "main-room", generation: 1, callerClaimed: false, agentClaimed: true },
    state: "active",
    runtimeRevision: 1,
    activeCallId: null,
    controller: { controlledByThisTab: true, epoch: 1, leaseExpiresAt: "2026-09-06T00:01:00Z" },
  };
  const client: RoomAccessClient = {
    controllerId: "tab_controller_guided",
    getPublicAccess: vi.fn().mockResolvedValue(publicAccess),
    getCurrentSession: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 404, code: "SESSION_REQUIRED", message: "Join the room." }),
    recoverSession: vi.fn().mockRejectedValue({ name: "RoomApiError", status: 404, code: "SESSION_REQUIRED", message: "Join the room." }),
    join: vi.fn().mockResolvedValue(agentSession),
    claimController: vi.fn(),
    releaseController: vi.fn(),
    leaveSession: vi.fn().mockResolvedValue(undefined),
    setPresence: vi.fn().mockResolvedValue({ state: "available", availableSince: "2026-09-06T00:00:05Z", leaseExpiresAt: "2026-09-06T00:00:35Z" }),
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
  };

  render(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" liveClient={client} />);
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(screen.getByText("Step 2 of 11")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Go live" }));
  expect(await screen.findByText("Waiting for a live call")).toBeVisible();
  await waitFor(() => expect(client.join).toHaveBeenCalledWith("agent", publicAccess, expect.any(String)));
  await waitFor(() => expect(client.setPresence).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "Back to walkthrough" }));
  await waitFor(() => expect(client.leaveSession).toHaveBeenCalled());
  expect(screen.getByText("Step 2 of 11")).toBeVisible();
  expect(screen.queryByText("Waiting for a live call")).not.toBeInTheDocument();
});

test("the production wiring fetches the package descriptor then the named recording and compiles it", async () => {
  const fetchSpy = mockFetchJson({
    "/api/v1/demo": PACKAGE,
    "/demo-recordings/declined-card.json": {
      schemaVersion: "companion_recording_v1",
      package: "cymbal-health",
      golden: "declined-card",
      recordedAt: "2026-09-06T00:00:00.000Z",
      events: MINIMAL_SCRIPT.checkpoints[0]!.events,
      checkpoints: [{ id: "one", title: "First checkpoint", afterSequence: 2, target: { surface: "transcript" } }],
    },
  });

  render(<GuidedAgentApp initialMode="demo" />);
  expect(await screen.findByText("Step 1 of 1")).toBeVisible();
  expect(screen.getByRole("heading", { name: "First checkpoint" })).toBeVisible();
  expect(fetchSpy).toHaveBeenCalledWith("/api/v1/demo", expect.anything());
  expect(fetchSpy.mock.calls.some(([url]) => url === "/demo-recordings/declined-card.json")).toBe(true);
});

test("an invalid recording shows a local error with no live fallback", async () => {
  mockFetchJson({
    "/api/v1/demo": PACKAGE,
    "/demo-recordings/declined-card.json": { schemaVersion: "companion_recording_v0" },
  });

  render(<GuidedAgentApp initialMode="demo" />);
  expect(await screen.findByRole("alert")).toHaveTextContent(/schemaVersion/i);
  expect(screen.queryByRole("button", { name: "Advance demo" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("switch", { name: "Demo mode" }));
  expect(screen.getByText("Live assistance is not connected yet.")).toBeVisible();
});

test("an injected script never fetches package or recording data", () => {
  const fetch = vi.spyOn(window, "fetch").mockRejectedValue(new Error("Unexpected network"));
  render(<GuidedAgentApp script={guidedDemoScript} initialMode="demo" />);
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(fetch).not.toHaveBeenCalled();
});


test("an unconfigured build explains the missing recording without fetching one", async () => {
  const fetchSpy = mockFetchJson({ "/api/v1/demo": { ...PACKAGE, golden: null } });
  render(<GuidedAgentApp initialMode="demo" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("No guided recording configured");
  expect(fetchSpy.mock.calls.some(([url]) => String(url).startsWith("/demo-recordings/"))).toBe(false);
});
