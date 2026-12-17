// REQ-I11b: every reactive answer bubble carries a small provenance
// footer — grounded by tool(s), by source count, or (honest marker,
// never red) neither. Mirrors the transcript's TurnTranslation.test.tsx
// harness style.
import { AssistantRuntimeProvider } from "@assistant-ui/react";
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { CompanionClientState, ReactiveMessage, ToolExecutionRecord } from "@gecx/companion-kit";

import { Thread } from "@/baseline/components/assistant-ui/thread";

import { AnswerProvenanceFooter } from "./AnswerProvenance";
import { useCompanionChatRuntime } from "./useCompanionChatRuntime";

// Exercises the real mapping in useCompanionChatRuntime.ts (kit
// ReactiveMessage -> assistant-ui thread message + provenance metadata)
// plus the AnswerProvenanceFooter MessageTail slot, without the reactive
// composer/welcome slots, so these checks focus on answer provenance.
function Harness({ assist }: { assist: CompanionClientState }) {
  const runtime = useCompanionChatRuntime(assist);
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <Thread autoFocus={false} components={{ MessageTail: AnswerProvenanceFooter }} />
    </AssistantRuntimeProvider>
  );
}

function makeAssist(overrides: Partial<CompanionClientState> = {}): CompanionClientState {
  return {
    conversationId: "call-123",
    lastSequence: 1,
    lastCommittedTurnIndex: -1,
    seenEventIds: {},
    isStreaming: false,
    isGenerating: false,
    guidances: [],
    workflow: null,
    reactiveThread: [],
    operations: {},
    pendingGates: {},
    executedTools: [],
    toolExecutions: [],
    blackboard: {},
    smartReplies: [],
    summary: null,
    translations: {},
    statuses: [],
    callSession: null,
    ...overrides,
  };
}

function makeExecution(overrides: Partial<ToolExecutionRecord> = {}): ToolExecutionRecord {
  return {
    executionId: "exec-1",
    displayName: "optum_financial_policy_search",
    state: "COMPLETED",
    ...overrides,
  };
}

const reactiveThread: ReactiveMessage[] = [
  { id: "q1", role: "user", content: "What's my balance?", timestamp: "2026-09-05T00:00:00Z" },
  {
    id: "a1",
    role: "assistant",
    content: "Your balance is $50.",
    timestamp: "2026-09-05T00:00:01Z",
    toolExecutions: [
      makeExecution({ resultPreview: "balance: 50.00 USD" /* must never surface in the footer */ }),
    ],
  },
  { id: "q2", role: "user", content: "What's the refund policy?", timestamp: "2026-09-05T00:00:02Z" },
  {
    id: "a2",
    role: "assistant",
    content: "Refunds are processed within 30 days.",
    timestamp: "2026-09-05T00:00:03Z",
    grounding: [
      { title: "Refund Policy", uri: "https://example.com/refunds" },
      { title: "FAQ", uri: "https://example.com/faq" },
    ],
  },
  { id: "q3", role: "user", content: "Anything else I should know?", timestamp: "2026-09-05T00:00:04Z" },
  {
    id: "a3",
    role: "assistant",
    content: "I'm not certain, you may want to check with a specialist.",
    timestamp: "2026-09-05T00:00:05Z",
  },
];

test("an answer with toolExecutions is marked grounded by the tool's display name", () => {
  render(<Harness assist={makeAssist({ reactiveThread })} />);
  expect(screen.getByText("Grounded by optum_financial_policy_search")).toBeInTheDocument();
});

test("an answer with grounding sources but no tool calls shows a source count", () => {
  render(<Harness assist={makeAssist({ reactiveThread })} />);
  expect(screen.getByText("Sources: 2")).toBeInTheDocument();
});

test("an answer with neither tool calls nor grounding is marked unverified, not in red", () => {
  render(<Harness assist={makeAssist({ reactiveThread })} />);
  const label = screen.getByText("Answered without a tool or source");
  expect(label).toBeInTheDocument();
  const footer = label.closest("p");
  expect(footer?.className).toContain("text-muted-foreground");
  expect(footer?.className).not.toContain("destructive");
});

test("tool executions joined with a comma when there is more than one, and raw results never surface", () => {
  const multiTool: ReactiveMessage[] = [
    {
      id: "a1",
      role: "assistant",
      content: "Done.",
      timestamp: "2026-09-05T00:00:00Z",
      toolExecutions: [
        makeExecution({ executionId: "e1", displayName: "tool_a" }),
        makeExecution({
          executionId: "e2",
          displayName: "tool_b",
          resultPreview: "super-secret-raw-result",
        }),
      ],
    },
  ];
  render(<Harness assist={makeAssist({ reactiveThread: multiTool })} />);
  expect(screen.getByText("Grounded by tool_a, tool_b")).toBeInTheDocument();
  expect(screen.queryByText(/super-secret-raw-result/)).not.toBeInTheDocument();
});

test("user turns never carry the provenance footer", () => {
  render(<Harness assist={makeAssist({ reactiveThread })} />);
  const userTurn = screen.getByText("What's my balance?").closest('[data-role="user"]');
  expect(userTurn?.textContent).not.toMatch(/Grounded by|Sources:|Answered without/);
});
