import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { AudioTransportChooser } from "./AudioTransportChooser";

test("selects the browser microphone and phone transports within what the surface exposes", () => {
  const onChange = vi.fn();
  render(
    <AudioTransportChooser
      onChange={onChange}
      pairedAvailable
      pairedSeating
      phoneAvailable
      value="browser_microphone"
    />,
  );

  const mic = screen.getByRole("button", { name: "Browser mic" });
  expect(mic).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByRole("button", { name: "Phone" }));
  expect(onChange).toHaveBeenCalledWith("twilio_phone");
  fireEvent.click(mic);
  expect(onChange).toHaveBeenCalledWith("browser_microphone");
});

test("paired browser navigates to the paired room instead of selecting a start transport", () => {
  const onChange = vi.fn();
  render(
    <AudioTransportChooser
      onChange={onChange}
      pairedAvailable
      pairedSeating
      phoneAvailable
      value="browser_microphone"
    />,
  );

  const paired = screen.getByRole("link", { name: "Paired browser" });
  expect(paired).toHaveAttribute("href", "/join.html");
  expect(onChange).not.toHaveBeenCalled();
});

test("fails closed honestly when a transport's runtime capability is absent", () => {
  render(
    <AudioTransportChooser
      onChange={vi.fn()}
      pairedAvailable={false}
      pairedSeating
      phoneAvailable={false}
      value="browser_microphone"
    />,
  );

  const phone = screen.getByRole("button", { name: "Phone" });
  expect(phone).toBeDisabled();
  expect(phone).toHaveAttribute("title", "Phone-in is not configured on this deployment");
  const paired = screen.getByRole("button", { name: "Paired browser" });
  expect(paired).toBeDisabled();
  expect(paired).toHaveAttribute("title", "The paired room is not running on this deployment");
});

test("a single-player surface mounts no paired option", () => {
  render(
    <AudioTransportChooser
      onChange={vi.fn()}
      pairedAvailable
      pairedSeating={false}
      phoneAvailable
      value="browser_microphone"
    />,
  );

  expect(screen.queryByRole("link", { name: "Paired browser" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Paired browser" })).not.toBeInTheDocument();
});

test("disables every selection while a call is starting or active", () => {
  const onChange = vi.fn();
  render(
    <AudioTransportChooser
      disabled
      onChange={onChange}
      pairedAvailable
      pairedSeating
      phoneAvailable
      value="twilio_phone"
    />,
  );

  expect(screen.getByRole("button", { name: "Browser mic" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Phone" })).toBeDisabled();
});
