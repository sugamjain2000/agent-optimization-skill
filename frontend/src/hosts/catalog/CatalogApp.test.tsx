import { render, screen } from "@testing-library/react";

import { CatalogApp } from "./CatalogApp";

test("renders palette, elevation, and every fixture scenario", () => {
  render(<CatalogApp />);
  expect(screen.getByRole("heading", { name: /console catalog/i })).toBeInTheDocument();
  expect(screen.getByText("--primary")).toBeInTheDocument();
  for (const name of ["connecting", "liveTextRich", "liveVoice", "ended", "providerFailed"]) {
    expect(screen.getByRole("button", { name: new RegExp(name) })).toBeInTheDocument();
  }
});

test("scenarios mount their cockpit only while expanded", async () => {
  render(<CatalogApp />);
  // liveTextRich is open by default; connecting is collapsed.
  const connecting = screen.getByRole("button", { name: /connecting/ });
  expect(connecting).toHaveAttribute("aria-expanded", "false");
  connecting.click();
  await screen.findAllByRole("button", { name: /start conversation/i });
  expect(connecting).toHaveAttribute("aria-expanded", "true");
});

test("voice scenarios render no composer — turn input is a transport property", async () => {
  render(<CatalogApp />);
  const voiceToggle = screen.getByRole("button", { name: /liveVoice/ });
  voiceToggle.click();
  const voice = (await screen.findByRole("button", { name: /liveVoice/ })).parentElement!;
  const text = screen.getByRole("button", { name: /liveTextRich/ }).parentElement!;
  expect(voice.querySelectorAll('input[aria-label$="message"]')).toHaveLength(0);
  expect(text.querySelectorAll('input[aria-label$="message"]').length).toBeGreaterThan(0);
});

test("theme toggles apply the documented classes to the root element", async () => {
  const { getByRole } = render(<CatalogApp />);
  getByRole("button", { name: /use gecx theme/i }).click();
  await screen.findByRole("button", { name: /gecx theme on/i });
  expect(document.documentElement.classList.contains("gecx")).toBe(true);

  getByRole("button", { name: /^dark$/i }).click();
  await screen.findByRole("button", { name: /dark on/i });
  expect(document.documentElement.classList.contains("dark")).toBe(true);
  expect(document.documentElement.classList.contains("gecx-dark")).toBe(true);
  expect(document.documentElement.classList.contains("gecx")).toBe(false);
});
