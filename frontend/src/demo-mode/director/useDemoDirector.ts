// The demo director: a live envelope injector over a mock-transport kit
// client. Every button on the director bar emits real companion_event_v1
// envelopes into the same client + chrome fold the live console uses, so
// a full click-through exercises exactly the production rendering path —
// including timed behaviors (pending translation, running tools, the
// reactive thinking state).
//
// Demo chrome only: this module never ships in the customer host.
import {
  HeadlessCompanionClient,
  type CompanionClientState,
  type CompanionEnvelopeV1,
  type CompanionPayload,
} from "@gecx/companion-kit";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CockpitActions } from "../../cockpit/CockpitGrid";
import { buildKitActions } from "../../state/kitActions";
import { foldChrome, type ChromeView } from "../../state/conversationState";

const CALLER_TURNS = [
  "Hi — my card was declined at the pharmacy this morning.",
  "I also have a question about a reimbursement I submitted.",
  "It was for claim C-1042, from two weeks ago.",
  "Okay — what do I need to upload?",
];

const CALLER_TURNS_ES = [
  "Hola — mi tarjeta fue rechazada en la farmacia esta mañana.",
  "También tengo una pregunta sobre un reembolso que envié.",
  "Fue por la reclamación C-1042, de hace dos semanas.",
  "De acuerdo — ¿qué necesito subir?",
];

const CALLER_TRANSLATIONS = [
  "Hi — my card was declined at the pharmacy this morning.",
  "I also have a question about a reimbursement I submitted.",
  "It was for claim C-1042, from two weeks ago.",
  "Okay — what do I need to upload?",
];

const AGENT_TURNS = [
  "I can see the decline — let me check your card status.",
  "Thanks for your patience while I pull that up.",
  "Your card is suspended pending documentation for claim C-1042.",
  "I'll send you a secure upload link for the receipt.",
];

const AGENT_TRANSLATIONS_ES = [
  "Veo el rechazo — permítame revisar el estado de su tarjeta.",
  "Gracias por su paciencia mientras lo consulto.",
  "Su tarjeta está suspendida pendiente de documentación para la reclamación C-1042.",
  "Le enviaré un enlace seguro para subir el recibo.",
];

const GUIDANCE_SPECIMENS: CompanionPayload[] = [
  {
    type: "proactive_guidance",
    guidanceId: "gid_demo_facts",
    contentId: "cid_demo_facts",
    title: "Declined card: establish current facts",
    suggestedAction: {
      guideline:
        "Present the current card state and the latest denial before interpreting history.",
      state: "ACTIVE",
    },
    instructionSource: {
      condition: "The member reports a declined card.",
      actions: [
        "Retrieve card context for the current call.",
        "Present current card state and latest denial first.",
      ],
    },
    toolExecutions: [
      {
        executionId: "tx_demo_ctx",
        displayName: "optum_financial_context_bridge",
        tool: "",
        action: "",
        state: "COMPLETED",
        resultPreview:
          "Card ending 4417 is suspended pending documentation for claim C-1042.",
        truncated: false,
      },
    ],
  },
  {
    type: "proactive_guidance",
    guidanceId: "gid_demo_policy",
    contentId: "cid_demo_policy",
    title: "Substantiation policy",
    suggestedAction: {
      guideline:
        "A card is suspended when required claim documentation is not received within 60 days. The suspension lifts automatically once the receipt is approved — no manual reactivation is needed.",
      state: "ACTIVE",
    },
    knowledgeSources: [
      {
        title: "Card suspension and substantiation policy",
        uri: "https://example.com/policies/substantiation",
      },
    ],
  },
  {
    type: "proactive_guidance",
    guidanceId: "gid_demo_reply",
    contentId: "cid_demo_reply",
    title: "Offer the secure upload path",
    suggestedReply: {
      text: "I can send you a secure link to upload the receipt for claim C-1042 — the suspension lifts automatically once it's approved.",
      confidence: 0.92,
    },
  },
];

const STATUS_STATES = ["failed", "truncated", "unavailable", "unsupported"] as const;
const SENTIMENTS = [
  { sentiment: "NEGATIVE", score: -0.6 },
  { sentiment: "NEUTRAL", score: 0.1 },
  { sentiment: "POSITIVE", score: 0.7 },
] as const;

function workflowSnapshot(step: number): CompanionPayload {
  const states = (index: number) =>
    index < step ? ("DONE" as const) : index === step ? ("ACTIVE" as const) : ("NOT_STARTED" as const);
  return {
    type: "workflow_state",
    workflow: {
      workflowId: "wf_demo",
      workflowDisplayName: "Card Decline SOP",
      executionState: step > 2 ? "COMPLETED" : "RUNNING",
      activeStepId: `wd_${Math.min(step, 2)}`,
      steps: [
        {
          stepId: "wd_0",
          stepTitle: "Verify member identity",
          state: states(0),
          collectedVariables: step > 0 ? { member_id: "M-0000" } : undefined,
        },
        {
          stepId: "wd_1",
          stepTitle: "Locate the declined transaction",
          state: states(1),
          description: "Confirm the terminal, amount, and denial reason with the member.",
          requiredVariables: ["claim_number"],
        },
        { stepId: "wd_2", stepTitle: "Explain next steps", state: states(2) },
      ],
    },
  };
}

interface DemoDirector {
  chrome: ChromeView;
  assist: CompanionClientState;
  client: HeadlessCompanionClient;
  actions: CockpitActions;
  translationMode: boolean;
  setTranslationMode: (on: boolean) => void;
  reset: () => void;
  startText: () => void;
  startVoice: () => void;
  endConversation: () => void;
  failConversation: () => void;
  callerTurn: () => void;
  agentTurn: () => void;
  sendTurn: (role: "end_user" | "human_agent", text: string) => void;
  pushGuidance: () => void;
  pushSmartReplies: () => void;
  pushSentiment: () => void;
  pushStatus: () => void;
  pushSummary: () => void;
  advanceWorkflow: () => void;
  pushGate: () => void;
  runTool: () => void;
  failTool: () => void;
  operatorAsks: () => void;
}

export function useDemoDirector(): DemoDirector {
  const [generation, setGeneration] = useState(0);
  const [events, setEvents] = useState<CompanionEnvelopeV1[]>([]);
  const [translationMode, setTranslationMode] = useState(false);
  const counters = useRef({
    sequence: 0,
    caller: 0,
    agent: 0,
    guidance: 0,
    sentiment: 0,
    status: 0,
    workflow: 0,
    tool: 0,
    operation: 0,
  });

  const client = useMemo(() => {
    void generation;
    return new HeadlessCompanionClient({
      baseUrl: "mock://demo-portal",
      conversationId: `conv_demo_${generation}`,
      transport: "mock",
    });
  }, [generation]);

  const [assist, setAssist] = useState(client.state);
  useEffect(() => {
    setAssist(client.state);
    return client.subscribe(setAssist);
  }, [client]);

  const emit = useCallback(
    (kind: string, payload: CompanionPayload) => {
      const sequence = ++counters.current.sequence;
      const envelope: CompanionEnvelopeV1 = {
        schemaVersion: "companion_event_v1",
        eventId: `evt_demo_${sequence}`,
        conversationId: client.state.conversationId,
        sequence,
        occurredAt: new Date().toISOString(),
        kind,
        payload,
      };
      setEvents((previous) => [...previous, envelope]);
      client.ingestEnvelope(envelope);
    },
    [client],
  );

  const chrome = useMemo(() => foldChrome(events), [events]);
  const actions = useMemo(() => buildKitActions(client), [client]);

  const reset = useCallback(() => {
    counters.current = {
      sequence: 0,
      caller: 0,
      agent: 0,
      guidance: 0,
      sentiment: 0,
      status: 0,
      workflow: 0,
      tool: 0,
      operation: 0,
    };
    setEvents([]);
    setGeneration((value) => value + 1);
  }, []);

  const humanTurn = useCallback(
    (role: "end_user" | "human_agent") => {
      const index =
        role === "end_user"
          ? counters.current.caller++ % CALLER_TURNS.length
          : counters.current.agent++ % AGENT_TURNS.length;
      const messageId = `msg_demo_${role}_${index}_${counters.current.sequence + 1}`;
      const text =
        role === "end_user"
          ? translationMode
            ? CALLER_TURNS_ES[index]!
            : CALLER_TURNS[index]!
          : AGENT_TURNS[index]!;
      emit("message.upsert", { type: "human_message", messageId, authorRole: role, text });
      if (translationMode) {
        // The translation follows the turn (A4 ordering) — the delay
        // shows the pending spinner on the live turn.
        const translated =
          role === "end_user" ? CALLER_TRANSLATIONS[index]! : AGENT_TRANSLATIONS_ES[index]!;
        setTimeout(() => {
          emit("translation", {
            type: "translation",
            messageId,
            originalText: text,
            translatedText: translated,
            sourceLanguage: role === "end_user" ? "es" : "en",
            targetLanguage: role === "end_user" ? "en" : "es",
            authorRole: role,
          });
        }, 1400);
      }
    },
    [emit, translationMode],
  );

  const director = useMemo(
    (): Omit<
      DemoDirector,
      "chrome" | "assist" | "client" | "actions" | "translationMode" | "setTranslationMode"
    > => ({
      reset,
      startText: () =>
        emit("conversation.state", {
          type: "conversation_state",
          stage: "active_text",
          modality: "text",
        }),
      startVoice: () => {
        emit("conversation.state", {
          type: "conversation_state",
          stage: "active_voice",
          modality: "voice",
        });
        emit("participant.media", {
          type: "participant_media",
          speaker: "CALLER",
          state: "live",
          muted: false,
        });
        emit("participant.media", {
          type: "participant_media",
          speaker: "ADVOCATE",
          state: "live",
          muted: false,
        });
      },
      endConversation: () =>
        emit("conversation.state", { type: "conversation_state", stage: "ended" }),
      failConversation: () => {
        emit("companion.surface.upsert", {
          type: "companion_status",
          stage: "reactive",
          state: "failed",
          code: "SUGGESTION_PROVIDER_ERROR",
          message: "The suggestion provider returned an error.",
        });
        emit("conversation.state", {
          type: "conversation_state",
          stage: "failed",
          failureCode: "PROVIDER_SETUP_FAILED",
        });
      },
      callerTurn: () => humanTurn("end_user"),
      agentTurn: () => humanTurn("human_agent"),
      sendTurn: (role, text) => {
        const messageId = `msg_typed_${counters.current.sequence + 1}`;
        emit("message.upsert", { type: "human_message", messageId, authorRole: role, text });
        if (translationMode) {
          // Typed turns get a clearly-synthetic translation so the
          // pending spinner resolves in translation-mode demos.
          setTimeout(() => {
            emit("translation", {
              type: "translation",
              messageId,
              originalText: text,
              translatedText: `(demo translation) ${text}`,
              targetLanguage: role === "end_user" ? "en" : "es",
              authorRole: role,
            });
          }, 1400);
        }
      },
      pushGuidance: () => {
        const specimen = GUIDANCE_SPECIMENS[counters.current.guidance++ % GUIDANCE_SPECIMENS.length]!;
        emit("companion.surface.upsert", specimen);
      },
      pushSmartReplies: () =>
        emit("companion.surface.upsert", {
          type: "smart_reply",
          replies: [
            { replyId: "sr_demo_1", text: "I can check that card status for you right now." },
            { replyId: "sr_demo_2", text: "Let me pull up the outstanding documentation." },
          ],
        }),
      pushSentiment: () => {
        const value = SENTIMENTS[counters.current.sentiment++ % SENTIMENTS.length]!;
        emit("companion.surface.upsert", { type: "sentiment", ...value });
      },
      pushStatus: () => {
        const state = STATUS_STATES[counters.current.status++ % STATUS_STATES.length]!;
        emit("companion.surface.upsert", {
          type: "companion_status",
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
        });
      },
      pushSummary: () =>
        emit("companion.surface.upsert", {
          type: "summary",
          summaryId: "sum_demo",
          generator: "agent-assist",
          sections: {
            SITUATION: "Member's card was declined at a pharmacy.",
            ACTION: "Agent reviewed card status and outstanding documentation.",
            RESOLUTION: "Member will upload the receipt for claim C-1042.",
            CUSTOMER_SATISFACTION: "Satisfied",
            ENTITIES: "Claim C-1042; pharmacy transaction",
          },
        }),
      advanceWorkflow: () =>
        emit("workflow.update", workflowSnapshot(counters.current.workflow++ % 4)),
      pushGate: () =>
        emit("gate.pending", {
          type: "gate_pending",
          gate: {
            id: `gate_demo_${counters.current.sequence + 1}`,
            gateId: `gate_demo_${counters.current.sequence + 1}`,
            executionId: "tx_demo_gate",
            actionDescription:
              "Send the member a secure documentation-upload link for claim C-1042.",
            parameterSummary: { claim: "C-1042", channel: "secure message" },
            status: "PENDING",
            timestamp: new Date().toISOString(),
          },
        }),
      runTool: () => {
        const executionId = `tx_demo_run_${++counters.current.tool}`;
        emit("tool.execution", {
          type: "tool_execution",
          execution: {
            executionId,
            displayName: "optum_financial_policy_search",
            tool: "",
            action: "",
            state: "TRIGGERED",
            truncated: false,
            executedAt: new Date().toISOString(),
          },
        });
        setTimeout(() => {
          emit("tool.execution", {
            type: "tool_execution",
            execution: {
              executionId,
              displayName: "optum_financial_policy_search",
              tool: "",
              action: "",
              state: "COMPLETED",
              resultPreview:
                "Substantiation policy: cards suspend when required claim documentation is outstanding for 60 days.",
              truncated: false,
              executedAt: new Date().toISOString(),
            },
          });
        }, 1600);
      },
      failTool: () =>
        emit("tool.execution", {
          type: "tool_execution",
          execution: {
            executionId: `tx_demo_fail_${++counters.current.tool}`,
            displayName: "pharmacy_refill",
            tool: "",
            action: "",
            state: "FAILED",
            error: "A2A_UNAUTHENTICATED: the pharmacy specialist rejected the credentials.",
            retryable: true,
            truncated: false,
            executedAt: new Date().toISOString(),
          },
        }),
      operatorAsks: () => {
        const operationId = `op_demo_${++counters.current.operation}`;
        // Canonical G15 choreography: the inquiry carries the question,
        // operation.update carries only lifecycle (repeating the
        // question there would churn the inquiry message's identity in
        // the kit reducer — G15 residual).
        emit("operator.inquiry", {
          type: "operator_inquiry",
          inquiryId: `inq_demo_${operationId}`,
          question: "What's the substantiation policy for suspended cards?",
          operationId,
        });
        emit("operation.update", {
          type: "operation_update",
          operationId,
          state: "submitted",
        });
        setTimeout(() => {
          emit("message.upsert", {
            type: "companion_message",
            messageId: `cmsg_demo_${operationId}`,
            role: "companion",
            parts: [
              {
                type: "text",
                text: "Cards are **suspended pending documentation** when a required receipt is outstanding for 60 days. The suspension lifts automatically once the document is approved.",
              },
              {
                type: "citation",
                title: "Substantiation policy",
                uri: "https://example.com/policies/substantiation",
              },
            ],
            operationId,
          });
          emit("operation.update", { type: "operation_update", operationId, state: "completed" });
        }, 2000);
      },
    }),
    [emit, humanTurn, reset, translationMode],
  );

  return {
    chrome,
    assist,
    client,
    actions,
    translationMode,
    setTranslationMode,
    ...director,
  };
}
