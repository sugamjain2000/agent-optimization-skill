type ReadinessFetcher = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>;

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

/** The readyz capability categories the console surface needs, each exact.
 * Everything unreadable fails closed to false. */
interface ConsoleCapabilities {
  pairedRuntime: boolean;
  presenterVoice: boolean;
  telephony: boolean;
}

export async function readConsoleCapabilities(
  fetcher: ReadinessFetcher = globalThis.fetch.bind(globalThis),
): Promise<ConsoleCapabilities> {
  const closed: ConsoleCapabilities = {
    pairedRuntime: false,
    presenterVoice: false,
    telephony: false,
  };
  try {
    const response = await fetcher("/api/readyz", {
      cache: "no-store",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
      method: "GET",
    });
    if (!response.ok) return closed;
    const readiness = record(await response.json());
    const capabilities = record(readiness?.capabilities);
    return {
      pairedRuntime: capabilities?.paired_runtime === "ready",
      presenterVoice: capabilities?.presenter_voice === "configured",
      telephony: capabilities?.telephony === "ready",
    };
  } catch {
    return closed;
  }
}

export async function readPresenterVoiceAvailability(
  fetcher?: ReadinessFetcher,
): Promise<boolean> {
  return (await readConsoleCapabilities(fetcher)).presenterVoice;
}

export type { ReadinessFetcher };
