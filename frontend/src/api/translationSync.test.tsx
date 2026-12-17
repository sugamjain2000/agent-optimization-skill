import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DemoDescriptorResponse } from "./contract";
import { deriveDemoCallerTurns, useTranslationSync } from "./translationSync";

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/");
});

describe("deriveDemoCallerTurns", () => {
  it("extracts [opening, ...details] from the first or matching scenario in callerBriefs and falls back to examplePrompts", () => {
    const withBriefs = {
      id: "cymbal-health",
      displayName: "Cymbal Health",
      golden: null,
      brand: { displayName: "Cymbal Health", shortName: "Cymbal", disclaimer: "" },
      customerCard: { fields: [], activity: [] },
      persona: { memberId: "CH-100", memberName: "Dana Rowe", plan: "Gold" },
      callerBriefs: [
        {
          id: "dana",
          name: "Dana Rowe",
          description: "HSA member",
          scenarios: [
            {
              id: "pharmacy-decline",
              title: "Pharmacy card decline",
              opening: "Hi, my HSA card was just declined at the pharmacy.",
              details: [
                "It was for an $84 prescription pickup.",
                "Can you tell me why the card is blocked?",
              ],
            },
          ],
        },
      ],
      examplePrompts: ["Fallback prompt 1"],
    } as unknown as DemoDescriptorResponse;

    expect(deriveDemoCallerTurns(withBriefs)).toEqual([
      { index: 0, text: "Hi, my HSA card was just declined at the pharmacy." },
      { index: 1, text: "It was for an $84 prescription pickup." },
      { index: 2, text: "Can you tell me why the card is blocked?" },
    ]);

    const fallbackOnly = {
      ...withBriefs,
      callerBriefs: [],
      examplePrompts: ["Where is my claim?", "Can I upload a receipt?"],
    } as unknown as DemoDescriptorResponse;

    expect(deriveDemoCallerTurns(fallbackOnly)).toEqual([
      { index: 0, text: "Where is my claim?" },
      { index: 1, text: "Can I upload a receipt?" },
    ]);
  });
});

describe("useTranslationSync", () => {
  it("hydrates enabled and customerLanguage from GET /api/v1/translation?callId=... and POSTs on toggle", async () => {
    const fetchMock = vi.spyOn(window, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.startsWith("/api/v1/translation?callId=") && init?.method === "GET") {
        return Response.json({
          callId: "call-hydrate-1",
          enabled: true,
          customerLanguage: "fr-FR",
        });
      }
      if (url === "/api/v1/translation" && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          call_id: string;
          enabled: boolean;
          customer_language: string;
        };
        return Response.json({
          callId: body.call_id,
          enabled: body.enabled,
          customerLanguage: body.customer_language,
        });
      }
      return new Response("Not Found", { status: 404 });
    });

    const { result } = renderHook(() =>
      useTranslationSync({
        activeCallId: "call-hydrate-1",
        syncEnabled: true,
        hasTranslations: false,
      }),
    );

    await waitFor(() => {
      expect(result.current.translationActive).toBe(true);
      expect(result.current.customerLanguage).toBe("fr-FR");
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/translation?callId=call-hydrate-1",
      expect.objectContaining({ method: "GET", credentials: "include" }),
    );

    act(() => {
      result.current.toggleTranslation(false);
    });
    expect(result.current.translationActive).toBe(false);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/translation",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            call_id: "call-hydrate-1",
            enabled: false,
            customer_language: "fr-FR",
          }),
        }),
      );
    });
  });

  it("syncs pre-call toggle via POST /api/v1/translation when callId becomes active", async () => {
    window.history.replaceState({}, "", "/?lang=pt-BR");
    const fetchMock = vi.spyOn(window, "fetch").mockResolvedValue(
      Response.json({
        callId: "call-pre-1",
        enabled: true,
        customerLanguage: "pt-BR",
      }),
    );

    const { result, rerender } = renderHook(
      ({ activeCallId }: { activeCallId: string | null }) =>
        useTranslationSync({
          activeCallId,
          syncEnabled: true,
          hasTranslations: false,
        }),
      { initialProps: { activeCallId: null as string | null } },
    );

    act(() => {
      result.current.toggleTranslation(true);
    });
    expect(result.current.translationActive).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();

    rerender({ activeCallId: "call-pre-1" });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/translation",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            call_id: "call-pre-1",
            enabled: true,
            customer_language: "pt-BR",
          }),
        }),
      );
    });
  });
});
