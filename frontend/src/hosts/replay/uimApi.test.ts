import { afterEach, expect, test, vi } from "vitest";
import {
  fetchReplayUimSession,
  fetchReplayUimStatus,
  replayUimControl,
} from "./uimApi";

const SESSION = {
  token: "jwt-token",
  conversationProfile: "projects/replay/locations/global/conversationProfiles/replay-profile",
  standbyConversation: "projects/replay/locations/global/conversations/standby",
  conversation: "projects/replay/locations/global/conversations/replay-pack",
};

const STATUS = {
  conversation: "projects/replay/locations/global/conversations/replay-pack",
  step: 3,
  total: 30,
  playing: false,
  finished: false,
  beats: [{ step: 1, title: "Opening" }],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

function responding(payload: unknown, status = 200) {
  return vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), {
    status, headers: { "Content-Type": "application/json" },
  }));
}

test("the session route posts the demo selection and returns the connector contract", async () => {
  const fetcher = responding(SESSION);
  vi.stubGlobal("fetch", fetcher);
  const session = await fetchReplayUimSession("cb5a4a73-c8f9-41e2-991b-e7a840c3b545");
  expect(session).toEqual(SESSION);
  const [url, init] = fetcher.mock.calls[0]!;
  expect(url).toBe("/api/v1/uim/notifier-token");
  expect(init.method).toBe("POST");
  expect(JSON.parse(init.body as string)).toEqual({ replayId: "cb5a4a73-c8f9-41e2-991b-e7a840c3b545" });
});

test("the session route works without a demo selection and rejects invalid shapes", async () => {
  const fetcher = responding(SESSION);
  vi.stubGlobal("fetch", fetcher);
  await fetchReplayUimSession(null);
  expect(JSON.parse(fetcher.mock.calls[0]![1].body as string)).toEqual({});

  vi.stubGlobal("fetch", responding({ token: 1 }));
  await expect(fetchReplayUimSession(null)).rejects.toThrow("invalid UI-module session");

  vi.stubGlobal("fetch", responding({}, 404));
  await expect(fetchReplayUimSession(null)).rejects.toThrow("HTTP 404");
});

test("the status route queries the selected demo and validates the cursor", async () => {
  const fetcher = responding(STATUS);
  vi.stubGlobal("fetch", fetcher);
  const status = await fetchReplayUimStatus("cb5a4a73-c8f9-41e2-991b-e7a840c3b545");
  expect(status.step).toBe(3);
  expect(fetcher.mock.calls[0]![0]).toBe(
    "/api/replay/uim/status?replayId=cb5a4a73-c8f9-41e2-991b-e7a840c3b545"
  );

  vi.stubGlobal("fetch", responding({ ...STATUS, beats: [{ step: "x", title: 1 }] }));
  await expect(fetchReplayUimStatus(null)).rejects.toThrow("invalid UI-module status");
});

test("controls post the action and surface the remount flag", async () => {
  const fetcher = responding({ ...STATUS, remount: true });
  vi.stubGlobal("fetch", fetcher);
  const result = await replayUimControl("seek", null, 2);
  expect(result.remount).toBe(true);
  const [url, init] = fetcher.mock.calls[0]!;
  expect(url).toBe("/api/replay/uim/seek");
  expect(JSON.parse(init.body as string)).toEqual({ step: 2 });

  vi.stubGlobal("fetch", responding({}, 404));
  await expect(replayUimControl("play", null)).rejects.toThrow("replay play failed: HTTP 404");
});
