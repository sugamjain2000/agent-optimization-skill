import { StrictMode } from "react";
import { renderHook } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { useAttachmentSrc } from "./use-attachment-src";

const attachment = vi.hoisted(() => ({ value: {} as { type?: string; file?: File; content?: { type: "image"; image: string }[] } }));
vi.mock("@assistant-ui/react", () => ({ useAuiState: (selector: (state: { attachment: typeof attachment.value }) => unknown) => selector({ attachment: attachment.value }) }));
afterEach(() => vi.unstubAllGlobals());

test("object URLs follow the selected file and are all released under StrictMode", () => {
  const created: string[] = [];
  const revoke = vi.fn();
  const OriginalURL = URL;
  vi.stubGlobal("URL", class extends OriginalURL {
    static createObjectURL() { const url = `blob:preview-${created.length}`; created.push(url); return url; }
    static revokeObjectURL = revoke;
  });
  attachment.value = { type: "image", file: new File(["one"], "one.png") };
  const { result, rerender, unmount } = renderHook(useAttachmentSrc, { wrapper: StrictMode });
  const first = result.current;
  expect(first).toMatch(/^blob:preview-/);
  attachment.value = { type: "image", file: new File(["two"], "two.png") };
  rerender();
  expect(result.current).not.toBe(first);
  expect(revoke).toHaveBeenCalledWith(first);
  attachment.value = { type: "image", content: [{ type: "image", image: "https://example.com/preview.png" }] };
  rerender();
  expect(result.current).toBe("https://example.com/preview.png");
  unmount();
  expect(revoke.mock.calls.map(([url]) => url).sort()).toEqual([...created].sort());
});
