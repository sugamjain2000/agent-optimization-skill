import { afterEach, describe, expect, it, vi } from "vitest";

import { normalizeCallerTurns, synthesizeAndPlayCallerTurn } from "./callerTurnPlayback";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("callerTurnPlayback (GDC-012)", () => {
  it("normalizes string and structured caller turn items with language codes", () => {
    expect(
      normalizeCallerTurns([
        "  My HSA card was declined at Walgreens.  ",
        { text: "Hola, necesito ayuda con mi tarjeta.", language_code: "es-US" },
        "",
      ]),
    ).toEqual([
      {
        index: 0,
        text: "My HSA card was declined at Walgreens.",
        languageCode: "en-US",
      },
      {
        index: 1,
        text: "Hola, necesito ayuda con mi tarjeta.",
        languageCode: "es-US",
        language_code: "es-US",
      },
    ]);
  });

  it("posts presenter controller headers and payload to /api/v1/voice/caller-turn-audio", async () => {
    const fetchSpy = vi.spyOn(window, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ ok: true, duration_ms: 5 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await synthesizeAndPlayCallerTurn({
      sessionId: "presenter-call-42",
      text: "My card was declined at the pharmacy.",
      voiceName: "Charon",
      languageCode: "en-US",
      authority: { controllerId: "presenter-tab-1", epoch: 4 },
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0]!;
    expect(url).toBe("/api/v1/voice/caller-turn-audio");
    const headers = new Headers((init as RequestInit).headers);
    expect(headers.get("X-Presenter-Controller-ID")).toBe("presenter-tab-1");
    expect(headers.get("X-Presenter-Controller-Epoch")).toBe("4");
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({
      session_id: "presenter-call-42",
      call_id: "presenter-call-42",
      text: "My card was declined at the pharmacy.",
      voice_name: "Charon",
      language_code: "en-US",
      controller_id: "presenter-tab-1",
      controller_epoch: 4,
    });
  });
});
