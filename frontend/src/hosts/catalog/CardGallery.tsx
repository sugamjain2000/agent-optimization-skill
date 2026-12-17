// The card design surface: every assist-rail card as a standalone,
// labeled specimen at rail width, orx-flavored so all tool and knowledge
// types appear. This is where card design gets tweaked; the cockpit
// scenarios below show them in situ. Specimens are authored natively in
// the kit's shapes (migration M2) — the cards' prop types are the
// contract.
import {
  CompanionProvider,
  HeadlessCompanionClient,
  type ConfirmationGate,
  type CompanionStatusPayload,
  type GuidanceItem,
  type ReactiveMessagePartCitation,
  type SentimentPayload,
  type SummarySectionPayload,
  type WorkflowState,
} from "@gecx/companion-kit";
import {
  AssistantRuntimeProvider,
  useExternalStoreRuntime,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import { useMemo } from "react";

import { Thread } from "@/baseline/components/assistant-ui/thread";

import { HumanThread } from "../../cockpit/transcript/HumanThread";
import {
  TurnTranslation,
  turnTranslationMetadata,
} from "../../cockpit/transcript/TurnTranslation";
import { ReactiveComposer } from "../../cockpit/assist/reactive/ReactiveComposer";
import { CitationSources } from "../../cockpit/assist/proactive/CitationSources";
import { GateCard } from "../../cockpit/assist/proactive/GateCard";
import { GuidanceCard } from "../../cockpit/assist/proactive/GuidanceCard";
import { SentimentIndicator } from "../../cockpit/assist/proactive/SentimentIndicator";
import { SmartReplies } from "../../cockpit/assist/proactive/SmartReplies";
import { StatusNotice } from "../../cockpit/assist/proactive/StatusNotice";
import { SummaryCard } from "../../cockpit/assist/proactive/SummaryCard";
import { WorkflowCard } from "../../cockpit/assist/proactive/WorkflowCard";
import { ToolHistory, type ToolHistoryItem } from "../../cockpit/assist/reactive/ToolHistory";

const guidanceIdentity: GuidanceItem = {
  id: "gid_identity",
  title: "Protect the member before discussing coverage",
  instructionSource: {
    playbookName: "Protect the member before discussing coverage",
    condition: "A member starts a pharmacy-benefits conversation or provides an identifier.",
    actions: [
      "Confirm the member ID and date of birth before sharing account details.",
      "State that the advocate is reviewing demonstration data when appropriate.",
    ],
  },
};

const guidanceReply: GuidanceItem = {
  id: "gid_coverage",
  title: "Coverage question: consult the benefits specialist",
  suggestedAction: {
    guideline: "Present the specialist's response as general demonstration guidance.",
    state: "ACTIVE",
  },
  suggestedReply: {
    text: "Based on this demonstration, coverage information for Ozempic is not available. This is general guidance, not a member-record lookup.",
    confidence: 0.9,
  },
  toolExecutions: [
    {
      executionId: "tx_cov",
      displayName: "coverage_checker",
      tool: "",
      action: "",
      state: "COMPLETED",
      resultPreview: "Coverage information for Ozempic is not available in this reference build.",
      truncated: false,
    },
  ],
};

const guidanceKnowledge: GuidanceItem = {
  id: "gid_policy",
  title: "Prior authorization exceptions",
  // The generated answer IS the content; sources are just the provenance
  // link beneath it (design decision 2026-08-27).
  suggestedAction: {
    guideline:
      "Step therapy for GLP-1 medications does not apply when the ordering physician documents a contraindication to the preferred alternatives. In that case the prior authorization request routes to expedited clinical review, and the member's existing fills are unaffected while the exception is processed.",
    state: "ACTIVE",
  },
  knowledgeSources: [
    {
      title: "ORX-104: Prior authorization exceptions",
      uri: "https://example.com/orx/orx-104",
    },
  ],
};

const guidanceLong: GuidanceItem = {
  id: "gid_long",
  title: "Member context: establish bounded history",
  suggestedAction: {
    guideline:
      "Review the member's recent contact history before answering. The last three contacts concerned a rejected receipt for claim C-1042, a card decline at a pharmacy terminal, and a question about pending deposit availability. Treat the repeated pharmacy declines as a detected trend, not a confirmed cause.",
    state: "ACTIVE",
  },
  instructionSource: {
    playbookName: "Member context: establish bounded history",
    condition:
      "The interaction begins or the member provides the first card, funds, claim, documentation, or follow-up detail.",
    actions: [
      "Retrieve member context for the current call.",
      "Show relevant prior contact reasons, outcomes, unresolved items, and current high-priority signals.",
      "Label every item as a verified fact, detected trend, prediction, recommendation, or unavailable result.",
      "Do not fill missing fields or infer causes for the declines.",
    ],
  },
  knowledgeSources: [
    { title: "Bounded history policy", uri: "https://example.com/policies/bounded-history" },
  ],
};

const workflowSpecimen: WorkflowState = {
  workflowId: "wf_pharmacy_sop",
  workflowDisplayName: "Pharmacy Benefits SOP",
  executionState: "RUNNING",
  activeStepId: "s2",
  steps: [
    {
      stepId: "s1",
      stepTitle: "Verify member identity",
      state: "DONE",
      collectedVariables: { member_id: "M-0000", dob_verified: "yes" },
    },
    {
      stepId: "s2",
      stepTitle: "Refill inquiry",
      state: "ACTIVE",
      description: "Delegate refill status to the pharmacy specialist; relay its response.",
      requiredVariables: ["rx_number"],
    },
    { stepId: "s3", stepTitle: "Confirm resolution and follow-up", state: "NOT_STARTED" },
  ],
};

const gateSpecimen: ConfirmationGate = {
  id: "gate_refill",
  gateId: "gate_refill",
  executionId: "tx_refill",
  actionDescription: "Submit refill request for metformin 500mg (30-day supply).",
  parameterSummary: { medication: "metformin 500mg", supply: "30 days", pharmacy: "Main St #204" },
  status: "PENDING",
  timestamp: "2026-08-27T12:00:00Z",
};

const summarySpecimen: SummarySectionPayload = {
  summaryId: "sf_sum",
  generator: "agent-assist",
  sections: {
    SITUATION: "Member asked about a metformin refill and Ozempic coverage.",
    ACTION: "Advocate consulted the pharmacy and benefits specialists.",
    RESOLUTION: "Refill submitted; coverage question answered from policy.",
    CUSTOMER_SATISFACTION: "Satisfied",
    ENTITIES: "metformin; Ozempic; step therapy",
  },
};

const citationSpecimen: ReactiveMessagePartCitation[] = [
  {
    type: "citation",
    title: "Optum Rx step therapy policy (public)",
    uri: "https://example.com/policies/step-therapy",
    snippet:
      "Step therapy requires trying preferred alternatives before coverage of GLP-1 medications.",
  },
  { type: "citation", title: "ORX-104 (internal corpus)" },
];

const STATUS_STATES = ["failed", "truncated", "unavailable", "unsupported"] as const;

function statusSpecimen(state: (typeof STATUS_STATES)[number]): CompanionStatusPayload {
  return {
    stage: state === "failed" ? "reactive" : "proactive",
    state,
    code: `DEMO_${state.toUpperCase()}`,
    message:
      state === "failed"
        ? "The suggestion provider returned an error."
        : state === "truncated"
          ? "Some Agent Assist content was shortened to fit the contract bounds."
          : state === "unavailable"
            ? "The companion is temporarily unavailable."
            : "The provider sent content this console does not support yet.",
  };
}

const sentimentSpecimens: SentimentPayload[] = [
  { sentiment: "NEGATIVE", score: -0.6 },
  { sentiment: "NEUTRAL", score: 0.1 },
  { sentiment: "POSITIVE", score: 0.7 },
];

const toolHistorySpecimens: ToolHistoryItem[] = [
  {
    execution: {
      executionId: "tx_1",
      displayName: "coverage_checker",
      tool: "",
      action: "",
      state: "COMPLETED",
      resultPreview: "Coverage information for Ozempic is not available in this reference build.",
      truncated: false,
    },
    occurredAt: "2026-08-27T12:01:00Z",
    origin: "proactive",
  },
  {
    execution: {
      executionId: "tx_2",
      displayName: "pharmacy_refill",
      tool: "",
      action: "",
      state: "FAILED",
      error: "A2A_UNAUTHENTICATED: A2A call failed: the pharmacy specialist rejected the credentials.",
      retryable: true,
      truncated: false,
    },
    occurredAt: "2026-08-27T12:02:00Z",
    origin: "proactive",
  },
  {
    execution: {
      executionId: "tx_3",
      displayName: "current_public_optum_policy_search",
      tool: "",
      action: "",
      state: "TRIGGERED",
      truncated: false,
    },
    occurredAt: "2026-08-27T12:03:00Z",
    origin: "reactive",
  },
  {
    execution: {
      executionId: "tx_4",
      displayName: "orx_generate_interaction_reference",
      tool: "",
      action: "",
      state: "NEEDS_CONFIRMATION",
      confirmationPrompt: "Wants to generate an interaction reference for this research.",
      truncated: false,
    },
    occurredAt: "2026-08-27T12:04:00Z",
    origin: "reactive",
  },
];

// Live-translation turns: original utterance is the message text, the
// translation rides message metadata (the M3 chrome-fold join point) —
// wire shape: the kit `translation` kind.
const translationTurns: ThreadMessageLike[] = [
  {
    id: "tt_1",
    role: "user",
    content: [{ type: "text", text: "Hola, necesito ayuda con un resurtido de metformina." }],
    metadata: turnTranslationMetadata({
      state: "translated",
      text: "Hi, I need help with a metformin refill.",
      targetLanguage: "en",
    }),
  },
  {
    id: "tt_2",
    role: "assistant",
    content: [{ type: "text", text: "Of course — let me look up that prescription now." }],
    metadata: turnTranslationMetadata({
      state: "translated",
      text: "Por supuesto, permítame consultar esa receta ahora.",
      targetLanguage: "es",
    }),
  },
  {
    id: "tt_3",
    role: "user",
    content: [{ type: "text", text: "Gracias, también tengo una pregunta sobre la cobertura." }],
    metadata: turnTranslationMetadata({ state: "pending", targetLanguage: "en" }),
  },
];

// Minimal runtime so composer specimens (ComposerPrimitive) can render
// standalone in the gallery, with a mock kit client behind them for the
// kit's headless seams (speech input).
function SpecimenRuntime({
  children,
  messages = [],
}: {
  children: React.ReactNode;
  messages?: ThreadMessageLike[];
}) {
  const client = useMemo(
    () =>
      new HeadlessCompanionClient({
        baseUrl: "mock://gallery",
        conversationId: "conv_specimen",
        transport: "mock",
      }),
    [],
  );
  const runtime = useExternalStoreRuntime<ThreadMessageLike>({
    messages,
    onNew: async () => {},
    convertMessage: (message) => message,
  });
  return (
    <CompanionProvider client={client} autoConnect={false}>
      <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>
    </CompanionProvider>
  );
}

const NoComposer = () => null;

function Specimen({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="w-full max-w-[26rem]">
      <p className="mb-1.5 font-mono text-xs text-muted-foreground">{label}</p>
      {children}
    </div>
  );
}

export function CardGallery() {
  return (
    <div className="flex flex-wrap gap-x-8 gap-y-6">
      <Specimen label="guidance / instruction source + feedback">
        <GuidanceCard guidance={guidanceIdentity} onFeedback={() => {}} onComment={() => {}} />
      </Specimen>
      <Specimen label="guidance / sendable reply + tool">
        <GuidanceCard guidance={guidanceReply} onUseReply={() => {}} onFeedback={() => {}} onComment={() => {}} />
      </Specimen>
      <Specimen label="guidance / RAG answer + source link">
        <GuidanceCard guidance={guidanceKnowledge} onFeedback={() => {}} onComment={() => {}} />
      </Specimen>
      <Specimen label="guidance / long content → clamped + expandable">
        <GuidanceCard guidance={guidanceLong} onFeedback={() => {}} onComment={() => {}} />
      </Specimen>
      <Specimen label="workflow / SOP steps + variable capture (kit contract)">
        <WorkflowCard workflow={workflowSpecimen} onCaptureVariable={() => {}} />
      </Specimen>
      <Specimen label="reactive composer / voice input, no attachments">
        <SpecimenRuntime>
          <ReactiveComposer />
        </SpecimenRuntime>
      </Specimen>
      <Specimen label="confirmation gate (kit contract)">
        <GateCard gate={gateSpecimen} onDecide={() => {}} />
      </Specimen>
      <Specimen label="summary / generator sections">
        <SummaryCard sections={summarySpecimen.sections} />
      </Specimen>
      <Specimen label="citations / web + corpus">
        <CitationSources citations={citationSpecimen} />
      </Specimen>
      <Specimen label="smart replies">
        <SmartReplies
          replies={[
            { replyId: "sr_1", text: "I can check that refill status for you right now." },
            { replyId: "sr_2", text: "Let me verify your plan's step therapy rules." },
          ]}
          onUse={() => {}}
        />
      </Specimen>
      <Specimen label="sentiment / three values">
        <div className="flex flex-col gap-2">
          {sentimentSpecimens.map((sentiment) => (
            <SentimentIndicator key={sentiment.sentiment} sentiment={sentiment} />
          ))}
        </div>
      </Specimen>
      <Specimen label="status notices / all four states">
        <div className="flex flex-col gap-2">
          {STATUS_STATES.map((state) => (
            <StatusNotice key={state} status={statusSpecimen(state)} />
          ))}
        </div>
      </Specimen>
      <Specimen label="transcript / live translation (A4 wire shape)">
        <SpecimenRuntime messages={translationTurns}>
          <HumanThread className="h-[24rem] rounded-lg border [&_.aui-thread-root]:h-full">
            <Thread
              autoFocus={false}
              components={{ Composer: NoComposer, MessageTail: TurnTranslation }}
            />
          </HumanThread>
        </SpecimenRuntime>
      </Specimen>
      <Specimen label="tool history / completed, failed, in-flight, gate">
        <div className="h-[24rem] rounded-lg border">
          <ToolHistory entries={toolHistorySpecimens} />
        </div>
      </Specimen>
    </div>
  );
}
