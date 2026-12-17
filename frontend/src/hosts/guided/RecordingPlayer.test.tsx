import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { RecordingPlayer } from "./RecordingPlayer";
import { guidedDemoScript } from "./testFixtures";

afterEach(() => vi.restoreAllMocks());

test("the recording steps through its React assist workspace without fetching", () => {
  const fetch = vi.spyOn(window, "fetch").mockRejectedValue(new Error("Unexpected fetch"));
  render(<RecordingPlayer script={guidedDemoScript} initialPosition={-1}
    customer={{ fields: [{ label: "Customer", value: "Opening customer" }], activity: [] }} customerVisible
    header={<header>Recorded journey</header>} controls={<p>Host controls</p>} footer={<footer>Scripted demo</footer>}
    contextPanel={<section>Real CXAS context</section>} />);
  expect(screen.getByText("Opening context")).toBeVisible();
  expect(screen.getByText("Opening customer")).toBeVisible();
  expect(screen.getByRole("region", { name: "Proactive assistance" })).toBeInTheDocument();
  // There is no second assist renderer for recordings; the live module only
  // attaches to provider conversations.
  expect(screen.queryByRole("combobox", { name: "Assist view" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(screen.getByText("Step 2 of 11")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByText("Step 1 of 11")).toBeVisible();
  expect(screen.getByText("Real CXAS context")).toBeVisible();
  expect(fetch).not.toHaveBeenCalled();
});

test("changing host context and CRM keeps the recording bytes and selected checkpoint independent", () => {
  const original = JSON.stringify(guidedDemoScript);
  const fetch = vi.spyOn(window, "fetch").mockRejectedValue(new Error("Unexpected fetch"));
  function Host({ opening, customer }: { opening: string; customer: string }) {
    return <RecordingPlayer script={guidedDemoScript} initialPosition={-1} customerVisible
      customer={{ fields: [{ label: "Customer", value: customer }], activity: [] }}
      contextPanel={<section aria-label="Customer opening">{opening}</section>} />;
  }
  const { rerender } = render(<Host opening="Accepted customer context one" customer="First customer" />);
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  fireEvent.click(screen.getByRole("button", { name: "Advance demo" }));
  expect(screen.getByText("Step 2 of 11")).toBeVisible();
  rerender(<Host opening="Accepted customer context two" customer="Second customer" />);
  expect(screen.getByText("Step 2 of 11")).toBeVisible();
  expect(screen.getByText("Second customer")).toBeVisible();
  expect(screen.getByRole("region", { name: "Customer opening" })).toHaveTextContent("Accepted customer context two");
  expect(screen.queryByText("Accepted customer context one")).not.toBeInTheDocument();
  expect(JSON.stringify(guidedDemoScript)).toBe(original);
  expect(fetch).not.toHaveBeenCalled();
});
