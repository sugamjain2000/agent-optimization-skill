import { afterEach, describe, expect, it } from "vitest";

import {
  ensureSameOriginG3markWrapper,
  patchCompanionMarkdownInjector,
  renderCompanionMarkdownHtml,
} from "../companionUi";

afterEach(() => {
  delete window.loadG3markFullWrapper;
});

describe("g3markPatch", () => {
  it("renders escaped paragraphs, inline bold/code, and bullet lists on the same origin", async () => {
    ensureSameOriginG3markWrapper();
    const wrapper = await window.loadG3markFullWrapper!();
    const html = await wrapper.render(
      "Verify **identity** with `CH-40218` <script>alert(1)</script>\n- Ask for date of birth\n- Confirm active card",
    );
    expect(html).toBe(
      "<p>Verify <strong>identity</strong> with <code>CH-40218</code> &lt;script&gt;alert(1)&lt;/script&gt;</p>" +
        "<ul><li>Ask for date of birth</li><li>Confirm active card</li></ul>",
    );
    expect(renderCompanionMarkdownHtml("")).toBe("");
  });

  it("replaces g3mark_worker DI entries and adds accessible reactive header labels", () => {
    const root = document.createElement("div");
    const element = document.createElement("agent-assist-companion-agent");
    const header = document.createElement("div");
    header.className = "reactive-header";
    header.append(
      document.createElement("button"),
      document.createElement("button"),
      document.createElement("button"),
    );
    element.append(header);

    const brokenWorkerFactory = () => "g3mark_worker.js";
    const entry: { value: unknown } = { value: brokenWorkerFactory };
    (element as unknown as { dw: { records: Map<unknown, { value: unknown }> } }).dw = {
      records: new Map([["InjectionToken loadG3markFullWrapper", entry]]),
    };
    root.append(element);

    patchCompanionMarkdownInjector(root);

    expect(entry.value).toBe(window.loadG3markFullWrapper);
    const buttons = element.querySelectorAll(".reactive-header button");
    expect(buttons[0]?.getAttribute("aria-label")).toBe("Your assistant");
    expect(buttons[1]?.getAttribute("aria-label")).toBe("Summary");
  });
});
