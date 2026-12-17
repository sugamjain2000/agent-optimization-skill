import { fireEvent, render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";
import { ImageZoom } from "./image";
import { ReasoningRoot, ReasoningTrigger, ReasoningContent } from "./reasoning";
import { FileIconDisplay } from "./file";

test("image zoom begins closed for SSR and restores body scrolling after Escape", () => {
  const view = <ImageZoom src="https://example.com/image.png"><span>Preview</span></ImageZoom>;
  expect(renderToString(view)).not.toContain("image-zoom-overlay");
  const previous = document.body.style.overflow;
  document.body.style.overflow = "scroll";
  const { unmount } = render(view);
  fireEvent.click(screen.getByRole("button", { name: "Click to zoom image" }));
  expect(screen.getByRole("button", { name: "Close zoomed image" })).toBeInTheDocument();
  expect(document.body.style.overflow).toBe("hidden");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("button", { name: "Close zoomed image" })).not.toBeInTheDocument();
  expect(document.body.style.overflow).toBe("scroll");
  unmount(); document.body.style.overflow = previous;
});

test("reasoning keeps its initial resting preference and respects a later manual choice", () => {
  const view = (streaming: boolean, defaultOpen = false) => <ReasoningRoot streaming={streaming} defaultOpen={defaultOpen}><ReasoningTrigger /><ReasoningContent>Recorded reasoning</ReasoningContent></ReasoningRoot>;
  const { rerender } = render(view(false));
  expect(screen.getByRole("button", { name: "Reasoning" })).toHaveAttribute("aria-expanded", "false");
  rerender(view(true, true));
  expect(screen.getByRole("button", { name: "Reasoning" })).toHaveAttribute("aria-expanded", "true");
  rerender(view(false, true));
  expect(screen.getByRole("button", { name: "Reasoning" })).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(screen.getByRole("button", { name: "Reasoning" }));
  rerender(view(true)); rerender(view(false));
  expect(screen.getByRole("button", { name: "Reasoning" })).toHaveAttribute("aria-expanded", "true");
});

test("file icon selection changes category without replacing caller-provided content", () => {
  const { container, rerender } = render(<FileIconDisplay mimeType="image/png" />);
  expect(container.querySelector(".lucide-image")).not.toBeNull();
  rerender(<FileIconDisplay mimeType="APPLICATION/JSON" />);
  expect(container.querySelector(".lucide-braces")).not.toBeNull();
  rerender(<FileIconDisplay mimeType="image/png"><span>Custom icon</span></FileIconDisplay>);
  expect(screen.getByText("Custom icon")).toBeInTheDocument();
  expect(container.querySelector("svg")).toBeNull();
});
