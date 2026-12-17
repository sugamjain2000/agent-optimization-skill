// Client for the current demo build's public descriptor
// (`GET /api/v1/demo`, companion-design-library L2): brand, the
// customer card, example prompts, and the persona. Public, cacheable, no
// auth — see `middleware/gateway/src/companion_gateway/demo_build/routes.py`.
import type { DemoDescriptorResponse } from "./contract";

const DEMO_URL = "/api/v1/demo";

export class DemoApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "DemoApiError";
  }
}

export async function fetchDemo(): Promise<DemoDescriptorResponse> {
  const response = await fetch(DEMO_URL, { method: "GET" });
  if (!response.ok) {
    throw new DemoApiError(response.status, `GET ${DEMO_URL} failed (${response.status}).`);
  }
  return (await response.json()) as DemoDescriptorResponse;
}
