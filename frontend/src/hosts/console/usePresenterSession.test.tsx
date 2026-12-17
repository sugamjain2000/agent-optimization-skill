import { act, renderHook, waitFor } from "@testing-library/react";
import { StrictMode, type PropsWithChildren } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { PresenterApiError, type PresenterAccessClient } from "./presenterApi";
import { usePresenterSession } from "./usePresenterSession";

const session = {
  tenantSlug: "demo-tenant",
  roomSlug: "demo-room",
  roomGeneration: 1,
  runtimeRevision: 3,
  state: "active" as const,
  sessionExpiresAt: "2026-08-30T00:00:00Z",
  controllerEpoch: 4,
  controllerLeaseExpiresAt: "2026-08-29T15:00:30Z",
};

function client(overrides: Partial<PresenterAccessClient> = {}): PresenterAccessClient {
  return {
    controllerId: "presenter-tab-0001",
    primeBrowser: vi.fn().mockResolvedValue(undefined),
    recoverSession: vi.fn().mockResolvedValue(session),
    createSession: vi.fn().mockResolvedValue(session),
    getCurrentSession: vi.fn().mockResolvedValue(session),
    claimController: vi.fn().mockResolvedValue({
      epoch: 4,
      leaseExpiresAt: "2026-08-29T15:00:30Z",
    }),
    getCurrentCall: vi.fn().mockResolvedValue(null),
    startCall: vi.fn(),
    getCall: vi.fn(),
    endCall: vi.fn(),
    resetCall: vi.fn(),
    getEvents: vi.fn(),
    sendMessage: vi.fn(),
    ...overrides,
  };
}

afterEach(() => {
  vi.useRealTimers();
});

test("primes, recovers, verifies this tab, and restores the current call", async () => {
  const api = client();
  const { result } = renderHook(() => usePresenterSession(api));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  expect(api.primeBrowser).toHaveBeenCalledTimes(1);
  expect(api.recoverSession).toHaveBeenCalledTimes(1);
  expect(api.claimController).toHaveBeenCalledWith(false);
  expect(api.getCurrentCall).toHaveBeenCalledWith({
    controllerId: "presenter-tab-0001",
    epoch: 4,
  });
});

test("creates a presenter session only when browser recovery has no session", async () => {
  const api = client({
    recoverSession: vi.fn().mockRejectedValue(
      new PresenterApiError(404, "PRESENTER_SESSION_NOT_FOUND", "No session."),
    ),
  });
  const { result } = renderHook(() => usePresenterSession(api));

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  expect(api.createSession).toHaveBeenCalledTimes(1);
  expect(api.claimController).not.toHaveBeenCalled();
});

test("requires an explicit takeover and then restores protected state", async () => {
  const claimController = vi.fn()
    .mockRejectedValueOnce(new PresenterApiError(
      409,
      "PRESENTER_CONTROLLED_ELSEWHERE",
      "Another tab controls this presenter session.",
    ))
    .mockResolvedValueOnce({ epoch: 5, leaseExpiresAt: "2026-08-29T15:00:30Z" });
  const api = client({ claimController });
  const { result } = renderHook(() => usePresenterSession(api));

  await waitFor(() => expect(result.current.phase).toBe("takeover"));
  expect(api.getCurrentCall).not.toHaveBeenCalled();

  await act(() => result.current.takeOver());

  await waitFor(() => expect(result.current.phase).toBe("ready"));
  expect(claimController).toHaveBeenNthCalledWith(2, true);
  expect(result.current.authority).toEqual({
    controllerId: "presenter-tab-0001",
    epoch: 5,
  });
});

test("renews the controller lease on one bounded timer and fences a lost lease", async () => {
  vi.useFakeTimers();
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockRejectedValueOnce(new PresenterApiError(
      409,
      "PRESENTER_CONTROLLER_STALE",
      "This tab no longer controls the session.",
    ));
  const api = client({ claimController });
  const { result } = renderHook(() => usePresenterSession(api, { renewalMs: 15_000 }));

  await act(async () => Promise.resolve());
  expect(result.current.phase).toBe("ready");
  await act(async () => vi.advanceTimersByTimeAsync(15_000));

  expect(claimController).toHaveBeenCalledTimes(2);
  expect(result.current.phase).toBe("takeover");
});

test("StrictMode shares one bootstrap and cleanup stops controller renewal", async () => {
  vi.useFakeTimers();
  const api = client();
  const wrapper = ({ children }: PropsWithChildren) => <StrictMode>{children}</StrictMode>;
  const view = renderHook(() => usePresenterSession(api, { renewalMs: 15_000 }), { wrapper });

  await act(async () => Promise.resolve());
  expect(view.result.current.phase).toBe("ready");
  expect(api.primeBrowser).toHaveBeenCalledTimes(1);
  view.unmount();
  await act(async () => vi.advanceTimersByTimeAsync(45_000));
  expect(api.claimController).toHaveBeenCalledTimes(1);
});

test("does not overlap controller renewals when one request outlives the interval", async () => {
  vi.useFakeTimers();
  let resolveRenewal!: (value: { epoch: number; leaseExpiresAt: string }) => void;
  const deferredRenewal = new Promise<{ epoch: number; leaseExpiresAt: string }>((resolve) => {
    resolveRenewal = resolve;
  });
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockReturnValueOnce(deferredRenewal)
    .mockResolvedValue({ epoch: 4, leaseExpiresAt: "2026-08-29T15:01:00Z" });
  const api = client({ claimController });
  const { result } = renderHook(() => usePresenterSession(api, { renewalMs: 15_000 }));

  await act(async () => Promise.resolve());
  expect(result.current.phase).toBe("ready");
  await act(async () => vi.advanceTimersByTimeAsync(45_000));
  expect(claimController).toHaveBeenCalledTimes(2);

  await act(async () => resolveRenewal({
    epoch: 4,
    leaseExpiresAt: "2026-08-29T15:00:45Z",
  }));
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(claimController).toHaveBeenCalledTimes(3);
});

test("survives transient 503 renewal errors and keeps authority until lease expires", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-08-29T15:00:00Z"));
  const claimController = vi.fn()
    .mockResolvedValueOnce({ epoch: 4, leaseExpiresAt: "2026-08-29T15:00:30Z" })
    .mockRejectedValue(new PresenterApiError(
      503,
      "LEASE_RENEWAL_UNAVAILABLE",
      "Temporary server error during renewal.",
    ));
  const api = client({ claimController });
  const { result } = renderHook(() => usePresenterSession(api, { renewalMs: 15_000 }));

  await act(async () => Promise.resolve());
  expect(result.current.phase).toBe("ready");
  expect(result.current.authority).not.toBeNull();

  // Advance by 15s (15:00:15) - lease has not expired yet (expires at 15:00:30)
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(claimController).toHaveBeenCalledTimes(2);
  // Authority and ready phase are retained despite 503
  expect(result.current.phase).toBe("ready");
  expect(result.current.authority).toEqual({
    controllerId: "presenter-tab-0001",
    epoch: 4,
  });
  expect(result.current.notice).toBe("Temporary server error during renewal.");

  // Advance past expiry (15:00:30)
  await act(async () => vi.advanceTimersByTimeAsync(15_000));
  expect(claimController).toHaveBeenCalledTimes(3);
  // Now that the lease has expired, control ends
  expect(result.current.phase).toBe("unavailable");
  expect(result.current.authority).toBeNull();
});
