import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { ServingRevisionLabel } from "./ServingRevisionLabel";

afterEach(() => vi.unstubAllGlobals());

function stubHealth(body: unknown) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).endsWith("/api/healthz")) {
      return new Response(JSON.stringify(body), {
        headers: { "Content-Type": "application/json" },
      });
    }
    throw new Error(`unexpected fetch: ${String(input)}`);
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

test("shows the revision the gateway reports, not a browser constant", async () => {
  const fetch = stubHealth({ status: "ok", revision: "agent-assist-00042-abc" });
  render(<ServingRevisionLabel />);
  const label = await screen.findByText("Rev agent-assist-00042-abc");
  expect(label).toBeVisible();
  expect(label).toHaveAttribute("title", "Serving revision agent-assist-00042-abc");
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/healthz", expect.objectContaining({ method: "GET" }));
});

test("shows the explicit local-development fallback", async () => {
  stubHealth({ status: "ok", revision: "local" });
  render(<ServingRevisionLabel />);
  expect(await screen.findByText("Local build")).toBeVisible();
});

test("renders nothing when the field is absent or health is unreachable", async () => {
  stubHealth({ status: "ok" });
  const first = render(<ServingRevisionLabel />);
  await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
  expect(first.container).toBeEmptyDOMElement();

  vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
  const second = render(<ServingRevisionLabel />);
  await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
  expect(second.container).toBeEmptyDOMElement();
});
