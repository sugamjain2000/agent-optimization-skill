// Typed fixtures for the catalog host: every payload type and lifecycle
// state, authored in canonical companion_event_v1 form (the kit's wire
// contract). Raw provider captures never land here (see the
// source-extraction spec); fixtures are synthetic and written against
// the kit's types (the console defines no host-extension payloads since
// G15 made operator inquiries and operations kit-canonical).
//
// The `satisfies Record<CorePayloadType, …>` clause is the
// payload-exhaustiveness guard: a payload type added to the kit's union
// fails this module's build until a sample exists here.
import type {
  CompanionEnvelopeV1,
  CompanionPayload,
  HostExtensionPayload,
} from "@gecx/companion-kit";

type CorePayloadType = Exclude<CompanionPayload, HostExtensionPayload>["type"];

const CONVERSATION_ID = "conv_fixture_0001";

// The reactive answer's tool run: embedded on the companion message and
// also emitted as explicit tool.execution telemetry (how the normalizer
// feeds tool history).
const answerToolRecord = {
  executionId: "tx_policy_1",
  displayName: "optum_financial_policy_search",
  tool: "",
  action: "",
  state: "COMPLETED",
  resultPreview:
    "Substantiation policy: cards suspend when required claim documentation is outstanding for 60 days; suspension lifts on document approval.",
  truncated: false,
  executedAt: "2026-08-27T12:00:24Z",
} as const;

function envelope(
  sequence: number,
  kind: CompanionEnvelopeV1["kind"],
  payload: CompanionPayload,
): CompanionEnvelopeV1 {
  return {
    schemaVersion: "companion_event_v1",
    eventId: `evt_${String(sequence).padStart(4, "0")}`,
    conversationId: CONVERSATION_ID,
    sequence,
    occurredAt: new Date(1_787_800_000_000 + sequence * 4_000).toISOString(),
    kind,
    payload,
  };
}

export const samplesByType = {
  conversation_state: envelope(1, "conversation.state", {
    type: "conversation_state",
    stage: "active_text",
    modality: "text",
  }),
  participant_media: envelope(2, "participant.media", {
    type: "participant_media",
    speaker: "CALLER",
    state: "live",
    muted: false,
  }),
  human_message: envelope(3, "message.upsert", {
    type: "human_message",
    messageId: "msg_caller_1",
    authorRole: "end_user",
    text: "Hi — my card was declined at the pharmacy this morning.",
  }),
  proactive_guidance: envelope(4, "companion.surface.upsert", {
    type: "proactive_guidance",
    guidanceId: "gid_declined_card",
    contentId: "cid_declined_card_1",
    title: "Declined card: establish current facts",
    suggestedAction: {
      guideline:
        "Present the current card state and the latest denial before interpreting history.",
      state: "ACTIVE",
    },
    instructionSource: {
      playbookName: "Declined card: establish current facts",
      condition: "The member reports a declined card.",
      actions: [
        "Retrieve card context for the current call.",
        "Present current card state and latest denial first.",
      ],
    },
    knowledgeSources: [
      {
        title: "Card suspension and substantiation policy",
        uri: "https://example.com/policies/substantiation",
        snippets: [
          "A card is suspended when required documentation is not received within 60 days.",
        ],
      },
    ],
    suggestedQuestions: [
      {
        query: "Why would a card be suspended?",
        answer: "Most commonly a missing receipt or claim documentation.",
      },
    ],
    toolExecutions: [
      {
        executionId: "tx_ctx_1",
        displayName: "optum_financial_context_bridge",
        tool: "",
        action: "",
        state: "COMPLETED",
        resultPreview:
          'Card ending 4417 is suspended pending documentation for claim C-1042. Latest denial: "Authorization Prohibited" at the pharmacy terminal.',
        truncated: false,
        executedAt: "2026-08-27T12:00:12Z",
      },
    ],
  }),
  smart_reply: envelope(5, "companion.surface.upsert", {
    type: "smart_reply",
    replies: [
      { replyId: "sr_1", text: "I can see the decline — let me check your card status." },
      { replyId: "sr_2", text: "Thanks for your patience while I pull that up." },
    ],
  }),
  sentiment: envelope(6, "companion.surface.upsert", {
    type: "sentiment",
    sentiment: "NEGATIVE",
    score: -0.6,
    magnitude: 0.9,
  }),
  companion_message: envelope(7, "message.upsert", {
    type: "companion_message",
    messageId: "cmsg_answer_1",
    role: "companion",
    parts: [
      {
        type: "text",
        text: "The card is **suspended pending documentation** for claim C-1042. The suspension lifts automatically once the receipt is approved.",
      },
      {
        type: "citation",
        title: "Substantiation policy",
        uri: "https://example.com/policies/substantiation",
        snippet: "Cards suspend when documentation is outstanding for 60 days.",
      },
    ],
    operationId: "op_reactive_1",
    toolExecutions: [answerToolRecord],
  }),
  tool_execution: envelope(8, "tool.execution", {
    type: "tool_execution",
    execution: {
      executionId: "tx_ctx_1",
      displayName: "optum_financial_context_bridge",
      tool: "",
      action: "",
      state: "COMPLETED",
      resultPreview:
        'Card ending 4417 is suspended pending documentation for claim C-1042. Latest denial: "Authorization Prohibited" at the pharmacy terminal.',
      truncated: false,
      executedAt: "2026-08-27T12:00:12Z",
    },
  }),
  summary: envelope(9, "companion.surface.upsert", {
    type: "summary",
    summaryId: "sum_1",
    generator: "agent-assist",
    sections: {
      SITUATION: "Member's card was declined at a pharmacy.",
      ACTION: "Agent reviewed card status and outstanding documentation.",
      RESOLUTION: "Member will upload the receipt for claim C-1042.",
      CUSTOMER_SATISFACTION: "Satisfied",
      ENTITIES: "Claim C-1042; pharmacy transaction",
    },
  }),
  companion_status: envelope(10, "companion.surface.upsert", {
    type: "companion_status",
    stage: "proactive",
    state: "truncated",
    code: "GUIDANCE_TRUNCATED",
    message: "Some Agent Assist content was shortened to fit the contract bounds.",
  }),
  translation: envelope(11, "translation", {
    type: "translation",
    messageId: "msg_caller_1",
    originalText: "Hi — my card was declined at the pharmacy this morning.",
    translatedText: "Hola — mi tarjeta fue rechazada en la farmacia esta mañana.",
    sourceLanguage: "en",
    targetLanguage: "es",
    authorRole: "end_user",
  }),
  workflow_state: envelope(12, "workflow.update", {
    type: "workflow_state",
    workflow: {
      workflowId: "wf_card_decline",
      workflowDisplayName: "Card Decline SOP",
      executionState: "RUNNING",
      activeStepId: "ws_2",
      steps: [
        {
          stepId: "ws_1",
          stepTitle: "Verify member identity",
          state: "DONE",
          collectedVariables: { member_id: "M-0000" },
        },
        {
          stepId: "ws_2",
          stepTitle: "Locate the declined transaction",
          state: "ACTIVE",
          description: "Confirm the terminal, amount, and denial reason with the member.",
          requiredVariables: ["claim_number"],
        },
        { stepId: "ws_3", stepTitle: "Explain next steps", state: "NOT_STARTED" },
      ],
    },
  }),
  gate_pending: envelope(13, "gate.pending", {
    type: "gate_pending",
    gate: {
      id: "gate_docs_1",
      gateId: "gate_docs_1",
      executionId: "tx_docs_1",
      actionDescription: "Send the member a secure documentation-upload link for claim C-1042.",
      parameterSummary: { claim: "C-1042", channel: "secure message" },
      status: "PENDING",
      timestamp: "2026-08-27T12:00:30Z",
    },
  }),
  blackboard_update: envelope(14, "companion.surface.upsert", {
    type: "blackboard_update",
    variables: { claim_number: "C-1042" },
  }),
  // The reactive question/lifecycle pair (kit-canonical since G15).
  // Convention: the question travels on the inquiry; operation.update
  // carries lifecycle only.
  operator_inquiry: envelope(15, "operator.inquiry", {
    type: "operator_inquiry",
    inquiryId: "inq_reactive_1",
    question: "What's the substantiation policy for suspended cards?",
    operationId: "op_reactive_1",
  }),
  operation_update: envelope(16, "operation.update", {
    type: "operation_update",
    operationId: "op_reactive_1",
    state: "completed",
  }),
} satisfies Record<CorePayloadType, CompanionEnvelopeV1>;

function renumber(events: CompanionEnvelopeV1[]): CompanionEnvelopeV1[] {
  return events.map((entry, index) => ({
    ...entry,
    sequence: index + 1,
    eventId: `evt_${String(index + 1).padStart(4, "0")}`,
  }));
}

const s = samplesByType;

const agentReply = envelope(0, "message.upsert", {
  type: "human_message",
  messageId: "msg_agent_1",
  authorRole: "human_agent",
  text: "I can see the decline — let me check your card status.",
});

export const fixtureScenarios = {

  connecting: renumber([
    envelope(0, "conversation.state", { type: "conversation_state", stage: "starting" }),
  ]),
  liveTextEmptyGuidance: renumber([s.conversation_state, s.human_message, agentReply]),
  liveTextRich: renumber([
    s.conversation_state,
    s.human_message,
    s.proactive_guidance,
    s.tool_execution,
    s.smart_reply,
    s.sentiment,
    agentReply,
    s.operator_inquiry,
    s.companion_message,
    s.operation_update,
    envelope(0, "tool.execution", { type: "tool_execution", execution: answerToolRecord }),
    s.companion_status,
  ]),
  liveVoice: renumber([
    envelope(0, "conversation.state", {
      type: "conversation_state",
      stage: "active_voice",
      modality: "voice",
    }),
    s.participant_media,
    envelope(0, "participant.media", {
      type: "participant_media",
      speaker: "ADVOCATE",
      state: "live",
      muted: false,
    }),
    s.human_message,
    s.proactive_guidance,
  ]),
  reactiveThinking: renumber([
    s.conversation_state,
    s.human_message,
    envelope(0, "operator.inquiry", {
      type: "operator_inquiry",
      inquiryId: "inq_pending_1",
      question: "What's the current public policy on step therapy for GLP-1 medications?",
      operationId: "op_pending_1",
    }),
    envelope(0, "operation.update", {
      type: "operation_update",
      operationId: "op_pending_1",
      state: "submitted",
    }),
  ]),
  workflowAndGates: renumber([
    s.conversation_state,
    s.human_message,
    s.workflow_state,
    s.gate_pending,
    s.blackboard_update,
  ]),
  liveTranslation: renumber([
    s.conversation_state,
    envelope(0, "message.upsert", {
      type: "human_message",
      messageId: "msg_es_1",
      authorRole: "end_user",
      text: "Hola, mi tarjeta fue rechazada en la farmacia.",
    }),
    envelope(0, "translation", {
      type: "translation",
      messageId: "msg_es_1",
      originalText: "Hola, mi tarjeta fue rechazada en la farmacia.",
      translatedText: "Hi, my card was declined at the pharmacy.",
      sourceLanguage: "es",
      targetLanguage: "en",
      authorRole: "end_user",
    }),
    envelope(0, "message.upsert", {
      type: "human_message",
      messageId: "msg_en_1",
      authorRole: "human_agent",
      text: "I can see the decline — let me check your card status.",
    }),
    envelope(0, "translation", {
      type: "translation",
      messageId: "msg_en_1",
      originalText: "I can see the decline — let me check your card status.",
      translatedText: "Veo el rechazo — permítame revisar el estado de su tarjeta.",
      sourceLanguage: "en",
      targetLanguage: "es",
      authorRole: "human_agent",
    }),
    envelope(0, "message.upsert", {
      type: "human_message",
      messageId: "msg_es_2",
      authorRole: "end_user",
      text: "Gracias, también tengo una pregunta sobre un reembolso.",
    }),
  ]),
  ended: renumber([
    s.conversation_state,
    s.human_message,
    agentReply,
    s.summary,
    envelope(0, "conversation.state", { type: "conversation_state", stage: "ended" }),
  ]),
  providerFailed: renumber([
    s.conversation_state,
    s.human_message,
    envelope(0, "companion.surface.upsert", {
      type: "companion_status",
      stage: "reactive",
      state: "failed",
      code: "SUGGESTION_PROVIDER_ERROR",
      message: "The suggestion provider returned an error.",
    }),
    envelope(0, "conversation.state", {
      type: "conversation_state",
      stage: "failed",
      failureCode: "PROVIDER_SETUP_FAILED",
    }),
  ]),
};
