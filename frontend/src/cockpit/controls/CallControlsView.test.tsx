import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { CallControlsView } from "./CallControlsView";

test("ending requires confirmation and Cancel leaves the interaction running", () => {
  const end = vi.fn();
  render(<CallControlsView status="Connected · Text · 00:12" onEnd={end} />);
  fireEvent.click(screen.getByRole("button", { name: "End conversation" }));
  expect(end).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(end).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "End conversation" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm end" }));
  expect(end).toHaveBeenCalledTimes(1);
});
