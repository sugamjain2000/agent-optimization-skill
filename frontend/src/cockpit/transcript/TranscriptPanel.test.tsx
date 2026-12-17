import { fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { ChromeView } from "../../state/conversationState";
import { translationOf, useTranscriptRuntime } from "./useTranscriptRuntime";
import { TranscriptPanel } from "./TranscriptPanel";

const idleChrome: ChromeView = {
  stage: "active_text",
  failureCode: null,
  modality: "text",
  transcript: [],
  media: {},
  latestSequence: 0,
};

test("an in-progress turn survives host polling with an equivalent composer policy", () => {
  const sendTurn = vi.fn();
  const view = render(
    <TranscriptPanel
      chrome={idleChrome}
      onSendTurn={sendTurn}
      composerPolicy={{ caller: "hidden", agent: "interactive" }}
    />,
  );
  const input = screen.getByRole("textbox", { name: "Agent message" });
  fireEvent.change(input, { target: { value: "A turn still being typed" } });

  view.rerender(
    <TranscriptPanel
      chrome={{ ...idleChrome, latestSequence: 1 }}
      onSendTurn={sendTurn}
      composerPolicy={{ caller: "hidden", agent: "interactive" }}
    />,
  );

  expect(screen.getByRole("textbox", { name: "Agent message" })).toHaveValue(
    "A turn still being typed",
  );
});

test("a changing injected composer preserves its DOM identity and keyboard focus", () => {
  const view = render(<TranscriptPanel chrome={idleChrome} sample composer={<input aria-label="Recorded agent draft" readOnly value="Draft one" />} />);
  const input = screen.getByRole("textbox", { name: "Recorded agent draft" });
  input.focus();
  view.rerender(<TranscriptPanel chrome={idleChrome} sample composer={<input aria-label="Recorded agent draft" readOnly value="Draft two" />} />);
  expect(screen.getByRole("textbox", { name: "Recorded agent draft" })).toBe(input);
  expect(input).toHaveFocus();
  expect(input).toHaveValue("Draft two");
});


test("the agent uses outgoing bubbles and the caller uses incoming bubbles without changing speaker identity", () => {
  const transcript: ChromeView["transcript"] = [
    { type: "human_message", messageId: "caller-1", authorRole: "end_user", text: "Caller question", occurredAt: "2026-09-09T12:00:00Z" },
    { type: "human_message", messageId: "agent-1", authorRole: "human_agent", text: "Agent response", occurredAt: "2026-09-09T12:00:01Z" },
  ];
  render(<TranscriptPanel chrome={{ ...idleChrome, transcript }} sample />);
  expect(screen.getByText("Caller question").closest('[data-role]')).toHaveAttribute("data-role", "assistant");
  expect(screen.getByText("Agent response").closest('[data-role]')).toHaveAttribute("data-role", "user");
  expect(transcript.map(message => message.authorRole)).toEqual(["end_user", "human_agent"]);
  expect(screen.getAllByRole("button", { name: "Copy" })).toHaveLength(2);
  expect(screen.getByText(/^Caller ·/)).toBeVisible();
  expect(screen.getByText(/^Agent ·/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Refresh" })).not.toBeInTheDocument();
});

test("voice drafts use speaker bubbles and settle by identity without removing the other speaker or repeated words", async () => {
  const caller = { messageId: "voice-caller", authorRole: "end_user" as const, text: "Thank you", final: false };
  const agent = { messageId: "voice-agent", authorRole: "human_agent" as const, text: "You're welcome", final: false };
  const chrome = { ...idleChrome, modality: "voice" as const };
  const view = render(<TranscriptPanel chrome={chrome} sample provisionalTranscripts={[caller, agent]} />);
  expect(screen.getByText("Thank you").closest('[data-role]')).toHaveAttribute("data-role", "assistant");
  expect(screen.getByText("You're welcome").closest('[data-role]')).toHaveAttribute("data-role", "user");
  const committed = { type: "human_message" as const, messageId: caller.messageId, authorRole: caller.authorRole, text: "Thank you!", occurredAt: "2026-09-14T12:00:00Z" };
  view.rerender(<TranscriptPanel chrome={{ ...chrome, transcript: [committed] }} sample provisionalTranscripts={[{ ...caller, final: true }, agent]} />);
  await waitFor(() => expect(screen.queryByText("Thank you")).not.toBeInTheDocument());
  expect(screen.getByText("Thank you!")).toBeVisible();
  expect(screen.getByText("You're welcome")).toBeVisible();
  view.rerender(<TranscriptPanel chrome={{ ...chrome, transcript: [committed] }} sample provisionalTranscripts={[{ ...caller, messageId: "voice-next", text: "Thank you!" }, agent]} />);
  expect(screen.getAllByText("Thank you!")).toHaveLength(2);
});

test("settled speech leaves no draft branches in the transcript runtime", () => {
  const draft = { messageId: "partial-one", authorRole: "human_agent" as const, text: "Thanks", final: false };
  const committed = { type: "human_message" as const, messageId: "final-one", authorRole: draft.authorRole, text: "Thanks!", occurredAt: "2026-09-14T12:00:00Z" };
  const { result, rerender } = renderHook(({ chrome, drafts }) => useTranscriptRuntime(chrome, {}, false, drafts), {
    initialProps: { chrome: idleChrome, drafts: [draft] },
  });
  rerender({ chrome: { ...idleChrome, transcript: [committed] }, drafts: [] });
  expect(result.current.thread.export().messages.map(({ message }) => message.id)).toEqual(["final-one"]);
  rerender({ chrome: idleChrome, drafts: [] });
  expect(result.current.thread.export().messages).toEqual([]);
});

test("GDC-010: renders bidirectional translation toggle, skips turns settled while Off, and escapes spoken-number Markdown list prefixes", () => {
  const onToggleTranslation = vi.fn();
  const earlyTurn: ChromeView["transcript"][number] = {
    type: "human_message",
    messageId: "turn-off-1",
    authorRole: "end_user",
    text: "45167. My date of birth is May first.",
    occurredAt: "2026-09-14T12:00:00Z",
  };
  const view = render(
    <TranscriptPanel
      chrome={{ ...idleChrome, transcript: [earlyTurn] }}
      translationCapable
      translationActive={false}
      customerLanguage="es-US"
      onToggleTranslation={onToggleTranslation}
    />,
  );

  const toggle = screen.getByTestId("transcript-translation-toggle");
  expect(toggle).toHaveTextContent("ES ↔ EN · Off");
  fireEvent.click(toggle);
  expect(onToggleTranslation).toHaveBeenCalledWith(true);

  // Toggling On should NOT mark turns that settled while Off as pending
  view.rerender(
    <TranscriptPanel
      chrome={{ ...idleChrome, transcript: [earlyTurn] }}
      translationCapable
      translationActive
      customerLanguage="es-US"
      onToggleTranslation={onToggleTranslation}
    />,
  );
  expect(screen.getByTestId("transcript-translation-toggle")).toHaveTextContent("ES ↔ EN · On");
  expect(screen.queryByRole("status", { name: "Translating" })).not.toBeInTheDocument();

  // A new turn arriving while On DOES render as pending until translated
  const liveSpanishTurn: ChromeView["transcript"][number] = {
    type: "human_message",
    messageId: "turn-on-2",
    authorRole: "end_user",
    text: "Necesito reemplazar mi tarjeta.",
    occurredAt: "2026-09-14T12:00:05Z",
  };
  view.rerender(
    <TranscriptPanel
      chrome={{ ...idleChrome, transcript: [earlyTurn, liveSpanishTurn] }}
      translationCapable
      translationActive
      customerLanguage="es-US"
      onToggleTranslation={onToggleTranslation}
    />,
  );
  expect(screen.getByRole("status", { name: "Translating" })).toBeInTheDocument();

  // Verify spoken-number Markdown list-escape in runtime export
  const { result } = renderHook(() =>
    useTranscriptRuntime({ ...idleChrome, transcript: [earlyTurn] }, {}, false),
  );
  const exportedText = result.current.thread.export().messages[0]?.message.content[0];
  expect(exportedText).toMatchObject({
    type: "text",
    text: "45167\\. My date of birth is May first.",
  });

  // Verify text-fallback matching in translationOf when messageId differs
  expect(
    translationOf(
      liveSpanishTurn,
      {
        "provider-msg-99": {
          messageId: "provider-msg-99",
          originalText: "Necesito reemplazar mi tarjeta.",
          translatedText: "I need to replace my card.",
          targetLanguage: "en",
        } as unknown as NonNullable<Parameters<typeof translationOf>[1]>[string],
      },
      true,
    ),
  ).toEqual({
    state: "translated",
    text: "I need to replace my card.",
    targetLanguage: "en",
  });
});
