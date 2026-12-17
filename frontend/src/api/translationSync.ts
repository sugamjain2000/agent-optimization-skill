import { useCallback, useEffect, useRef, useState } from "react";

import type { CallerTurnItem } from "../media/callerTurnPlayback";
import type { DemoDescriptorResponse } from "./contract";
import { fetchDemo } from "./demo";

function readUrlSearch(): URLSearchParams | null {
  if (typeof window === "undefined") return null;
  try {
    return new URLSearchParams(window.location.search);
  } catch {
    return null;
  }
}

/**
 * Derive scripted caller turns for the 2-Mic Voice Duplex Caller Turn bar from
 * the active/first scenario's `[opening, ...details]` in `package.callerBriefs`,
 * falling back to `package.examplePrompts`.
 */
export function deriveDemoCallerTurns(
  descriptor: DemoDescriptorResponse | null | undefined,
  scenarioHint?: string | null,
): CallerTurnItem[] {
  if (!descriptor || typeof descriptor !== "object") return [];

  const resolvedHint = (
    scenarioHint ??
    readUrlSearch()?.get("scenario") ??
    readUrlSearch()?.get("scenarioId") ??
    readUrlSearch()?.get("character") ??
    readUrlSearch()?.get("characterId") ??
    ""
  ).trim();

  if (Array.isArray(descriptor.callerBriefs)) {
    let firstCandidate: string[] | null = null;
    for (const character of descriptor.callerBriefs) {
      if (!character || !Array.isArray(character.scenarios)) continue;
      for (const scenario of character.scenarios) {
        if (!scenario) continue;
        const lines = [
          typeof scenario.opening === "string" ? scenario.opening.trim() : "",
          ...(Array.isArray(scenario.details)
            ? scenario.details.map((line) => (typeof line === "string" ? line.trim() : ""))
            : []),
        ].filter((line) => line.length > 0);
        if (lines.length === 0) continue;
        if (resolvedHint && (scenario.id === resolvedHint || character.id === resolvedHint)) {
          return lines.map((text, index) => ({ index, text }));
        }
        if (firstCandidate === null) {
          firstCandidate = lines;
        }
      }
    }
    if (firstCandidate !== null) {
      return firstCandidate.map((text, index) => ({ index, text }));
    }
  }

  if (Array.isArray(descriptor.examplePrompts)) {
    const prompts = descriptor.examplePrompts
      .map((line) => (typeof line === "string" ? line.trim() : ""))
      .filter((line) => line.length > 0);
    if (prompts.length > 0) {
      return prompts.map((text, index) => ({ index, text }));
    }
  }

  return [];
}

/**
 * Resolves scripted caller turns from `GET /api/v1/demo` whenever an explicit
 * `callerTurns` list is not supplied on the host state.
 */
export function useDemoCallerTurns(
  explicit?: ReadonlyArray<string | CallerTurnItem> | undefined,
): ReadonlyArray<string | CallerTurnItem> {
  const hasExplicit = explicit !== undefined;
  const [packageTurns, setPackageTurns] = useState<CallerTurnItem[]>([]);

  useEffect(() => {
    if (hasExplicit) return;
    let cancelled = false;
    fetchDemo()
      .then((descriptor) => {
        if (cancelled) return;
        const derived = deriveDemoCallerTurns(descriptor);
        if (derived.length > 0) {
          setPackageTurns(derived);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [hasExplicit]);

  return hasExplicit && explicit ? explicit : packageTurns;
}

function parseServerLanguage(record: Record<string, unknown>): string | undefined {
  if (typeof record.customerLanguage === "string" && record.customerLanguage.trim()) {
    return record.customerLanguage.trim();
  }
  if (typeof record.customer_language === "string" && record.customer_language.trim()) {
    return record.customer_language.trim();
  }
  return undefined;
}

async function postTranslationState(
  callId: string,
  enabled: boolean,
  customerLanguage: string,
): Promise<{ enabled?: boolean | undefined; customerLanguage?: string | undefined } | null> {
  try {
    const response = await fetch("/api/v1/translation", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        call_id: callId,
        enabled,
        customer_language: customerLanguage,
      }),
    });
    if (!response.ok) return null;
    const data: unknown = await response.json().catch(() => null);
    if (typeof data !== "object" || data === null) return null;
    const record = data as Record<string, unknown>;
    return {
      enabled: typeof record.enabled === "boolean" ? record.enabled : undefined,
      customerLanguage: parseServerLanguage(record),
    };
  } catch {
    return null;
  }
}

/**
 * Synchronizes per-call `GDC-010` real-time translation state with the gateway's
 * `/api/v1/translation` service:
 *  - Optimistically updates `translationOverride` and `POST`s `{ call_id, enabled, customer_language }`
 *    on `toggleTranslation(enabled)` whenever `activeCallId` is live.
 *  - When `activeCallId` becomes live, pushes any pre-call / URL `translationOverride`
 *    via `POST /api/v1/translation`, or hydrates initial `{ enabled, customerLanguage }`
 *    from `GET /api/v1/translation?callId=...`.
 */
export function useTranslationSync({
  activeCallId,
  syncEnabled = true,
  hasTranslations,
}: {
  activeCallId: string | null;
  syncEnabled?: boolean | undefined;
  hasTranslations: boolean;
}): {
  customerLanguage: string;
  translationOverride: boolean | null;
  translationActive: boolean;
  toggleTranslation: (enabled: boolean) => void;
} {
  const [initialUrl] = useState(() => {
    const params = readUrlSearch();
    const rawLang = params?.get("customerLanguage") ?? params?.get("lang");
    const hasUrlLang = Boolean(rawLang && rawLang.trim());
    const translateParam = params?.get("translate");
    const override =
      translateParam === "1" || translateParam === "true"
        ? true
        : translateParam === "0" || translateParam === "false"
          ? false
          : null;
    return {
      lang: hasUrlLang && rawLang ? rawLang.trim() : "es-US",
      hasUrlLang,
      override,
    };
  });

  const [customerLanguage, setCustomerLanguage] = useState<string>(initialUrl.lang);
  const [translationOverride, setTranslationOverride] = useState<boolean | null>(
    initialUrl.override,
  );
  const [hydratedState, setHydratedState] = useState<{
    callId: string;
    enabled: boolean;
  } | null>(null);

  const mountedRef = useRef(true);
  const hasUrlLangRef = useRef(initialUrl.hasUrlLang);
  const activeCallIdRef = useRef(activeCallId);
  activeCallIdRef.current = activeCallId;
  const syncEnabledRef = useRef(syncEnabled);
  syncEnabledRef.current = syncEnabled;
  const customerLanguageRef = useRef(customerLanguage);
  customerLanguageRef.current = customerLanguage;
  const overrideRef = useRef<boolean | null>(translationOverride);
  overrideRef.current = translationOverride;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const toggleTranslation = useCallback((enabled: boolean) => {
    overrideRef.current = enabled;
    setTranslationOverride(enabled);
    const currentCallId = activeCallIdRef.current;
    if (!syncEnabledRef.current || !currentCallId) return;
    const lang = customerLanguageRef.current;
    void postTranslationState(currentCallId, enabled, lang).then((result) => {
      if (!mountedRef.current || activeCallIdRef.current !== currentCallId) return;
      const nextLang = result?.customerLanguage;
      if (nextLang) {
        setCustomerLanguage((prev) => (prev === nextLang ? prev : nextLang));
      }
    });
  }, []);

  useEffect(() => {
    if (!syncEnabled || !activeCallId) return;
    let cancelled = false;
    const currentOverride = overrideRef.current;
    const currentLang = customerLanguageRef.current;

    if (currentOverride !== null) {
      void postTranslationState(activeCallId, currentOverride, currentLang).then((result) => {
        if (cancelled || !mountedRef.current) return;
        const nextLang = result?.customerLanguage;
        if (nextLang) {
          setCustomerLanguage((prev) => (prev === nextLang ? prev : nextLang));
        }
      });
      return () => {
        cancelled = true;
      };
    }

    void (async () => {
      try {
        const response = await fetch(
          `/api/v1/translation?callId=${encodeURIComponent(activeCallId)}`,
          {
            method: "GET",
            credentials: "include",
          },
        );
        if (!response.ok || cancelled || !mountedRef.current) return;
        const data: unknown = await response.json().catch(() => null);
        if (typeof data !== "object" || data === null || cancelled || !mountedRef.current) return;
        if (overrideRef.current !== null) return;
        const record = data as Record<string, unknown>;
        const serverLang = parseServerLanguage(record);
        if (serverLang && !hasUrlLangRef.current) {
          setCustomerLanguage((prev) => (prev === serverLang ? prev : serverLang));
        }
        if (typeof record.enabled === "boolean") {
          const enabled = record.enabled;
          if (enabled) {
            setHydratedState({ callId: activeCallId, enabled: true });
          } else {
            setHydratedState((prev) => (prev === null ? null : { callId: activeCallId, enabled: false }));
          }
        }
      } catch {
        // Ignore offline or unmocked test environments.
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [activeCallId, syncEnabled]);

  const serverEnabled =
    hydratedState !== null && hydratedState.callId === activeCallId && hydratedState.enabled
      ? true
      : null;
  const translationActive = translationOverride ?? serverEnabled ?? hasTranslations;

  return {
    customerLanguage,
    translationOverride,
    translationActive,
    toggleTranslation,
  };
}
