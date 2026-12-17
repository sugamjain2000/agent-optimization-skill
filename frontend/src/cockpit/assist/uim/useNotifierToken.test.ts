import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import {
  clearNotifierTokenCache,
  useNotifierToken,
  useNotifierTokenState,
  type NotifierAuthority,
} from "./useNotifierToken";

const BODY = {
  token: "session-jwt",
  conversationProfile: "projects/p/locations/us/conversationProfiles/prof",
  standbyConversation: "projects/p/locations/us/conversations/standby",
};

const PRESENTER: NotifierAuthority = { controllerId: "presenter-controller", epoch: 3, scheme: "presenter" };
const AGENT: NotifierAuthority = { controllerId: "agent-controller", epoch: 7, scheme: "paired" };

function mockFetch(data: unknown = BODY, status = 200) {
  return vi.spyOn(window, "fetch").mockResolvedValue(
    new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }),
  );
}

function requestHeaders(fetch: ReturnType<typeof mockFetch>, call = 0): Headers {
  const init = fetch.mock.calls[call]?.[1] as RequestInit;
  return new Headers(init.headers);
}

afterEach(() => {
  clearNotifierTokenCache();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

test("disabled fetches nothing", () => {
  const fetch = mockFetch();
  const { result } = renderHook(() => useNotifierToken(false, null, PRESENTER));
  expect(result.current).toBeUndefined();
  expect(fetch).not.toHaveBeenCalled();
});

test("no controller authority fetches nothing — the gateway would only refuse it", () => {
  const fetch = mockFetch();
  const { result } = renderHook(() => useNotifierToken(true, null, null));
  expect(result.current).toBeUndefined();
  expect(fetch).not.toHaveBeenCalled();
});

test("posts the session request with presenter authority and returns the parsed token fields", async () => {
  const fetch = mockFetch();
  const { result } = renderHook(() => useNotifierToken(true, null, PRESENTER));
  await waitFor(() => expect(result.current?.token).toBe("session-jwt"));
  expect(fetch).toHaveBeenCalledWith("/api/v1/uim/notifier-token", expect.objectContaining({
    method: "POST",
    credentials: "same-origin",
    body: "{}",
  }));
  const headers = requestHeaders(fetch);
  expect(headers.get("X-Presenter-Controller-ID")).toBe("presenter-controller");
  expect(headers.get("X-Presenter-Controller-Epoch")).toBe("3");
  expect(result.current?.conversationProfile).toBe(BODY.conversationProfile);
  expect(result.current?.standbyConversation).toBe(BODY.standbyConversation);
  expect(result.current?.conversation).toBeUndefined();
});

test("paired authority sends the pilot controller headers", async () => {
  const fetch = mockFetch();
  const { result } = renderHook(() => useNotifierToken(true, null, AGENT));
  await waitFor(() => expect(result.current?.token).toBe("session-jwt"));
  const headers = requestHeaders(fetch);
  expect(headers.get("X-Pilot-Controller-ID")).toBe("agent-controller");
  expect(headers.get("X-Pilot-Controller-Epoch")).toBe("7");
  expect(headers.get("X-Presenter-Controller-ID")).toBeNull();
});

test("carries the call id and returns its bound conversation when known", async () => {
  const bound = "projects/p/locations/us/conversations/demo-abc";
  const fetch = mockFetch({ ...BODY, conversation: bound });
  const { result } = renderHook(() => useNotifierToken(true, "call-9", PRESENTER));
  await waitFor(() => expect(result.current?.conversation).toBe(bound));
  expect(fetch).toHaveBeenCalledWith("/api/v1/uim/notifier-token", expect.objectContaining({
    body: JSON.stringify({ callId: "call-9" }),
  }));
});

test("a failure clears the token so the panel stays on standby", async () => {
  mockFetch({ error: "unauthenticated" }, 401);
  const { result } = renderHook(() => useNotifierToken(true, null, PRESENTER));
  await waitFor(() => expect(window.fetch).toHaveBeenCalled());
  expect(result.current).toBeUndefined();
});

test("maps 404/405 to unconfigured and 409 to off without scheduling retries", async () => {
  mockFetch({ error: "not_found" }, 404);
  const { result: unconfigured } = renderHook(() => useNotifierTokenState(true, null, PRESENTER));
  await waitFor(() => expect(unconfigured.current.status).toBe("unconfigured"));
  expect(unconfigured.current.token).toBeUndefined();

  vi.restoreAllMocks();
  mockFetch({ error: "uim_disabled" }, 409);
  const { result: disabled } = renderHook(() => useNotifierTokenState(true, null, PRESENTER));
  await waitFor(() => expect(disabled.current.status).toBe("off"));
  expect(disabled.current.token).toBeUndefined();
});

test("retries after 10s on transient 503 failure and recovers to ready", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const fetchSpy = vi
    .spyOn(window, "fetch")
    .mockResolvedValueOnce(
      new Response(JSON.stringify({ error: "unavailable" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }),
    )
    .mockResolvedValueOnce(
      new Response(JSON.stringify(BODY), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

  const { result } = renderHook(() => useNotifierTokenState(true, "call-retry", PRESENTER));
  await waitFor(() => expect(result.current.status).toBe("failed"));
  expect(fetchSpy).toHaveBeenCalledTimes(1);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });

  await waitFor(() => expect(result.current.status).toBe("ready"));
  expect(result.current.token?.token).toBe("session-jwt");
});

test("fetches once authority arrives for the session", async () => {
  const fetch = mockFetch();
  const { rerender } = renderHook(
    ({ authority }) => useNotifierToken(true, null, authority),
    { initialProps: { authority: null as NotifierAuthority | null } },
  );
  expect(fetch).not.toHaveBeenCalled();
  rerender({ authority: PRESENTER });
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
});

test("refetches when the call changes so a new binding arrives", async () => {
  const fetch = mockFetch();
  const { rerender } = renderHook(
    ({ callId }) => useNotifierToken(true, callId, PRESENTER),
    { initialProps: { callId: "call-1" } },
  );
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  rerender({ callId: "call-2" });
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(fetch).toHaveBeenLastCalledWith("/api/v1/uim/notifier-token", expect.objectContaining({
    body: JSON.stringify({ callId: "call-2" }),
  }));
});
