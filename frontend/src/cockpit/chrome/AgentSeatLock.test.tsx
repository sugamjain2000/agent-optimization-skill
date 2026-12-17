import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AgentSeatLock } from "./AgentSeatLock";

describe("AgentSeatLock", () => {
  it("offers 1-click Use Here Instead takeover and Retry when another tab holds the seat", () => {
    const onTakeOver = vi.fn();
    const onRetry = vi.fn();

    render(
      <AgentSeatLock
        phase="takeover"
        onTakeOver={onTakeOver}
        onRetry={onRetry}
      />,
    );

    expect(screen.getByRole("heading", { name: /presenter open in another tab/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use Here Instead" }));
    expect(onTakeOver).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders alert diagnostics and retry action when unavailable", () => {
    const onRetry = vi.fn();
    render(
      <AgentSeatLock
        phase="unavailable"
        notice="Connection lost."
        onRetry={onRetry}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Connection lost.");
    fireEvent.click(screen.getByRole("button", { name: /retry protected connection/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
