// The demo portal drives the production cockpit through injected
// companion_event_v1 envelopes — including the timed behaviors (pending
// translation resolving, tools completing).
import { act, fireEvent, render, screen } from "@testing-library/react";

import { DemoPortalApp } from "./DemoPortalApp";

beforeEach(() => {
  // These tests exercise the React assistance surfaces; pin a react-marked
  // build so the resolver does not mount the Google module transport.
  vi.stubGlobal("__ASSIST_VIEW_SETTINGS__", { default: "custom", allow_switch: true });
  window.localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("director buttons drive the cockpit through real envelopes", () => {
  render(<DemoPortalApp />);
  fireEvent.click(screen.getByRole("button", { name: "Start text" }));
  expect(screen.getByLabelText("Call status")).toHaveTextContent("Connected · Text");

  fireEvent.click(screen.getByRole("button", { name: "Caller" }));
  expect(screen.getByText(/card was declined at the pharmacy/i)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Guidance" }));
  expect(screen.getAllByText("Declined card: establish current facts")[0]).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Gate" }));
  expect(screen.getByText("Confirmation needed")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Reset demo" }));
  expect(screen.queryByText("Confirmation needed")).not.toBeInTheDocument();
  // B6: the director's reset rebuilds the kit client from scratch (a new
  // generation), it never relies on an empty `guidances: []` payload to
  // clear the panel — so a prior scene's card is gone after reset too.
  expect(screen.queryByText("Declined card: establish current facts")).not.toBeInTheDocument();
});

test("translation mode: the turn shows pending, then the translation lands", () => {
  vi.useFakeTimers();
  render(<DemoPortalApp />);
  fireEvent.click(screen.getByRole("button", { name: "Start text" }));
  fireEvent.click(screen.getByRole("button", { name: "Translation" }));
  fireEvent.click(screen.getByRole("button", { name: "Caller" }));

  expect(screen.getByText(/mi tarjeta fue rechazada/i)).toBeInTheDocument();
  expect(screen.getByRole("status", { name: "Translating" })).toBeInTheDocument();

  act(() => {
    vi.advanceTimersByTime(1500);
  });
  expect(screen.getByText(/Hi — my card was declined at the pharmacy/i)).toBeInTheDocument();
  expect(screen.queryByRole("status", { name: "Translating" })).not.toBeInTheDocument();
});

test("a run tool goes triggered, then completes with its preview", () => {
  vi.useFakeTimers();
  render(<DemoPortalApp />);
  fireEvent.click(screen.getByRole("button", { name: "Start text" }));
  fireEvent.click(screen.getByRole("button", { name: "Run tool" }));
  fireEvent.click(screen.getByRole("tab", { name: /tool history/i }));
  expect(screen.getAllByText("triggered")[0]).toBeInTheDocument();

  act(() => {
    vi.advanceTimersByTime(1700);
  });
  expect(screen.getAllByText("completed")[0]).toBeInTheDocument();
  expect(screen.getAllByText(/cards suspend when required claim documentation/i)[0]).toBeInTheDocument();
});

test("Load recording steps the cockpit through checkpoints and disables ad hoc injection", async () => {
  const events = [
    {
      schemaVersion: "companion_event_v1" as const,
      eventId: "evt-1",
      conversationId: "conv-director-recording",
      sequence: 1,
      occurredAt: "2026-09-06T00:00:00.000Z",
      kind: "message.upsert",
      payload: { type: "human_message" as const, messageId: "msg-1", authorRole: "end_user" as const, text: "Hello there." },
    },
    {
      schemaVersion: "companion_event_v1" as const,
      eventId: "evt-2",
      conversationId: "conv-director-recording",
      sequence: 2,
      occurredAt: "2026-09-06T00:00:01.000Z",
      kind: "companion.surface.upsert",
      payload: { type: "summary" as const, summaryId: "sum-1", sections: { SITUATION: "All set." } },
    },
  ];
  vi.spyOn(window, "fetch").mockImplementation(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url === "/api/v1/demo") {
      return new Response(
        JSON.stringify({
          id: "cymbal-health",
          displayName: "Cymbal Health",
          brand: { displayName: "Cymbal Health", shortName: "Cymbal", disclaimer: "Synthetic." },
          customerCard: { fields: [], activity: [] },
          examplePrompts: ["a", "b", "c"],
          persona: { name: "Riley Okafor", memberId: "CH-40218", plan: "Choice Plus HDHP with HSA" },
          golden: "declined-card.json",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url === "/demo-recordings/declined-card.json") {
      return new Response(
        JSON.stringify({
          schemaVersion: "companion_recording_v1",
          package: "cymbal-health",
          golden: "declined-card",
          recordedAt: "2026-09-06T00:00:00.000Z",
          events,
          checkpoints: [
            { id: "start", title: "Start", afterSequence: 1, target: { surface: "transcript" } },
            { id: "wrap-up", title: "Wrap up", afterSequence: 2, target: { surface: "summary" } },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    return new Response("not found", { status: 404 });
  });

  render(<DemoPortalApp />);
  fireEvent.click(await screen.findByRole("button", { name: "Load recording" }));

  expect(await screen.findByText("Hello there.")).toBeVisible();
  expect(screen.getByText("1 / 2")).toBeVisible();
  expect(screen.getByRole("button", { name: "Start text" })).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "Advance" }));
  expect(screen.getByText("2 / 2")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "Summary" }));
  expect(screen.getByText("All set.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Advance" })).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByText("1 / 2")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Unload recording" }));
  expect(screen.getByRole("button", { name: "Load recording" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Start text" })).toBeEnabled();
});

test("operator asks: question appears, answer follows and question persists", () => {
  vi.useFakeTimers();
  render(<DemoPortalApp />);
  fireEvent.click(screen.getByRole("button", { name: "Start text" }));
  fireEvent.click(screen.getByRole("button", { name: "Operator asks" }));
  expect(screen.getByText(/substantiation policy for suspended cards/i)).toBeInTheDocument();

  act(() => {
    vi.advanceTimersByTime(2100);
  });
  expect(screen.getByText(/substantiation policy for suspended cards/i)).toBeInTheDocument();
  expect(screen.getByText(/suspended pending documentation/i)).toBeInTheDocument();
});
