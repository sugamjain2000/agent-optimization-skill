// Loads the current demo build's public descriptor once per mount.
// Hosts and cockpit panels read brand, the customer card, and example
// prompts from this instead of carrying package content in code
// (companion-design-library L2).
import { useEffect, useState } from "react";

import type { DemoDescriptorResponse } from "./contract";
import { fetchDemo, DemoApiError } from "./demo";

interface UseDemoResult {
  /** Null until the fetch resolves (or if it failed); never stale demo copy. */
  package: DemoDescriptorResponse | null;
  loading: boolean;
  error: string | null;
}

export function useDemo(): UseDemoResult {
  const [state, setState] = useState<UseDemoResult>({ package: null, loading: true, error: null });

  useEffect(() => {
    let cancelled = false;
    fetchDemo()
      .then(descriptor => {
        if (!cancelled) setState({ package: descriptor, loading: false, error: null });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const message = error instanceof DemoApiError ? error.message : "Failed to load the demo.";
        setState({ package: null, loading: false, error: message });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return state;
}
