import {
  AssistantRuntimeProvider,
  useExternalStoreRuntime,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import { render, screen } from "@testing-library/react";

import { Thread } from "@/baseline/components/assistant-ui/thread";

import { TurnTranslation, turnTranslationMetadata } from "./TurnTranslation";

const messages: ThreadMessageLike[] = [
  {
    id: "m1",
    role: "user",
    content: [{ type: "text", text: "Hola, necesito ayuda." }],
    metadata: turnTranslationMetadata({
      state: "translated",
      text: "Hi, I need help.",
      targetLanguage: "en",
    }),
  },
  {
    id: "m2",
    role: "assistant",
    content: [{ type: "text", text: "Of course, one moment." }],
    metadata: turnTranslationMetadata({ state: "pending", targetLanguage: "es" }),
  },
  {
    id: "m3",
    role: "user",
    content: [{ type: "text", text: "An untranslated turn." }],
  },
];

function Harness() {
  const runtime = useExternalStoreRuntime<ThreadMessageLike>({
    messages,
    onNew: async () => {},
    convertMessage: (message) => message,
  });
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <Thread autoFocus={false} components={{ MessageTail: TurnTranslation }} />
    </AssistantRuntimeProvider>
  );
}

test("translated turns keep the original primary and add a labeled translation", () => {
  render(<Harness />);
  expect(screen.getByText("Hola, necesito ayuda.")).toBeInTheDocument();
  expect(screen.getByText("Hi, I need help.")).toBeInTheDocument();
  // Both the translated and the pending turn carry the label.
  expect(screen.getAllByText("Translation")).toHaveLength(2);
  expect(screen.getByText("· en")).toBeInTheDocument();
});

test("a pending translation shows a translating status, not text", () => {
  render(<Harness />);
  expect(screen.getByRole("status", { name: "Translating" })).toBeInTheDocument();
  expect(screen.getByText("· es")).toBeInTheDocument();
});

test("untranslated turns render no translation block", () => {
  render(<Harness />);
  const untranslated = screen.getByText("An untranslated turn.").closest('[data-role="user"]');
  expect(untranslated?.textContent).not.toMatch(/Translation/);
});
