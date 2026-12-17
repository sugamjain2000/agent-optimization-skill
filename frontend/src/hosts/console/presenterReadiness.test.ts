import { describe, expect, it, vi } from "vitest";

import {
  readConsoleCapabilities,
  readPresenterVoiceAvailability,
  type ReadinessFetcher,
} from "./presenterReadiness";

function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    headers: { "Content-Type": "application/json" },
    status,
  });
}

describe("readPresenterVoiceAvailability", () => {
  it("enables presenter voice only for the exact configured capability", async () => {
    const fetcher = vi.fn<ReadinessFetcher>().mockResolvedValue(response({
      capabilities: {
        paired_voice: "unavailable",
        presenter_voice: "configured",
      },
    }));

    await expect(readPresenterVoiceAvailability(fetcher)).resolves.toBe(true);
    expect(fetcher).toHaveBeenCalledWith("/api/readyz", {
      cache: "no-store",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
      method: "GET",
    });
  });

  it.each([
    ["unavailable", { capabilities: { presenter_voice: "unavailable" } }],
    ["missing", { capabilities: { paired_voice: "configured" } }],
    ["malformed", { capabilities: ["presenter_voice", "configured"] }],
    ["wrong categorical value", { capabilities: { presenter_voice: "ready" } }],
  ])("fails closed when presenter voice is %s", async (_name, body) => {
    const fetcher = vi.fn<ReadinessFetcher>().mockResolvedValue(response(body));
    await expect(readPresenterVoiceAvailability(fetcher)).resolves.toBe(false);
  });

  it("fails closed on readiness HTTP, JSON, and fetch failures", async () => {
    const httpFailure = vi.fn<ReadinessFetcher>().mockResolvedValue(response({}, 503));
    const jsonFailure = vi.fn<ReadinessFetcher>().mockResolvedValue({
      ok: true,
      json: vi.fn().mockRejectedValue(new SyntaxError("invalid JSON")),
    } as unknown as Response);
    const fetchFailure = vi.fn<ReadinessFetcher>().mockRejectedValue(new TypeError("offline"));

    await expect(readPresenterVoiceAvailability(httpFailure)).resolves.toBe(false);
    await expect(readPresenterVoiceAvailability(jsonFailure)).resolves.toBe(false);
    await expect(readPresenterVoiceAvailability(fetchFailure)).resolves.toBe(false);
  });
});

describe("readConsoleCapabilities", () => {
  it("reads the exact categorical capabilities the chooser needs", async () => {
    const fetcher = vi.fn<ReadinessFetcher>().mockResolvedValue(response({
      capabilities: {
        paired_runtime: "ready",
        presenter_voice: "configured",
        telephony: "ready",
      },
    }));

    await expect(readConsoleCapabilities(fetcher)).resolves.toEqual({
      pairedRuntime: true,
      presenterVoice: true,
      telephony: true,
    });
    expect(fetcher).toHaveBeenCalledWith("/api/readyz", {
      cache: "no-store",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
      method: "GET",
    });
  });

  it.each([
    ["disabled telephony", { capabilities: { telephony: "disabled", presenter_voice: "configured" } }],
    ["missing telephony", { capabilities: { presenter_voice: "configured" } }],
    ["wrong telephony value", { capabilities: { telephony: "configured", presenter_voice: "configured" } }],
    ["malformed capabilities", { capabilities: ["telephony"] }],
    ["missing capabilities", {}],
  ])("fails the phone option closed on %s", async (_name, body) => {
    const fetcher = vi.fn<ReadinessFetcher>().mockResolvedValue(response(body));
    const capabilities = await readConsoleCapabilities(fetcher);
    expect(capabilities.telephony).toBe(false);
    expect(capabilities.pairedRuntime).toBe(false);
  });

  it("fails every capability closed on readiness failures", async () => {
    const httpFailure = vi.fn<ReadinessFetcher>().mockResolvedValue(response({}, 503));
    const fetchFailure = vi.fn<ReadinessFetcher>().mockRejectedValue(new TypeError("offline"));

    await expect(readConsoleCapabilities(httpFailure)).resolves.toEqual({
      pairedRuntime: false,
      presenterVoice: false,
      telephony: false,
    });
    await expect(readConsoleCapabilities(fetchFailure)).resolves.toEqual({
      pairedRuntime: false,
      presenterVoice: false,
      telephony: false,
    });
  });
});
