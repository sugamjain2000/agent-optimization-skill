// Client for the deployment's own health endpoint (`GET /api/healthz`).
// `revision` is optional on the wire: Cloud Run revisions carry their
// K_REVISION identity, local runs report "local", and older gateways may
// omit the field entirely.
import type { paths } from "./schema";

type HealthzResponse =
  paths["/api/healthz"]["get"]["responses"][200]["content"]["application/json"];

interface ServingHealth {
  status: string;
  /** Deployment revision identity, or undefined when the server omits it. */
  revision?: string | undefined;
}

export async function fetchHealth(): Promise<ServingHealth> {
  const response = await fetch("/api/healthz", {
    method: "GET",
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new Error(`GET /api/healthz failed (${response.status}).`);
  }
  const data = (await response.json()) as HealthzResponse;
  return {
    status: data["status"] ?? "",
    revision: data["revision"],
  };
}
