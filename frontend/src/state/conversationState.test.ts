// Two folds over one companion_event_v1 stream: the chrome fold here,
// the kit reducer (via foldAssist) for assist surfaces. These tests cover
// the chrome fold plus the console's kit-state selectors — the kit's own
// reducer behavior is tested in middleware/client/tests/.
import { fixtureScenarios, samplesByType } from "../fixtures/events";
import { foldAssist, selectToolHistory } from "./companionState";
import { foldChrome } from "./conversationState";

test("chrome fold: the rich scenario yields lifecycle and transcript", () => {
  const chrome = foldChrome(fixtureScenarios.liveTextRich);
  expect(chrome.stage).toBe("active_text");
  expect(chrome.modality).toBe("text");
  expect(chrome.transcript).toHaveLength(2);
  expect(chrome.latestSequence).toBe(fixtureScenarios.liveTextRich.length);
});

test("assist fold owns operations (G15-R1): per-op state drives isGenerating", () => {
  const assist = foldAssist(fixtureScenarios.liveTextRich);
  expect(assist.operations.op_reactive_1?.state).toBe("completed");
  expect(assist.isGenerating).toBe(false);
  const thinking = foldAssist(fixtureScenarios.reactiveThinking);
  expect(thinking.operations.op_pending_1?.state).toBe("submitted");
  expect(thinking.isGenerating).toBe(true);
});

test("assist fold: the rich scenario yields kit surfaces", () => {
  const assist = foldAssist(fixtureScenarios.liveTextRich);
  expect(assist.guidances).toHaveLength(1);
  expect(assist.guidances[0]?.title).toMatch(/declined card/i);
  // Since G15, replay reconstructs the operator's question ahead of the
  // answer, both joined by operationId.
  expect(assist.reactiveThread).toHaveLength(2);
  expect(assist.reactiveThread[0]?.role).toBe("user");
  expect(assist.reactiveThread[0]?.operationId).toBe("op_reactive_1");
  expect(assist.reactiveThread[1]?.role).toBe("assistant");
  expect(assist.reactiveThread[1]?.operationId).toBe("op_reactive_1");
  expect(assist.smartReplies?.length).toBeGreaterThan(0);
  expect(assist.sentiment?.sentiment).toBe("NEGATIVE");
  expect(assist.statuses?.[0]?.state).toBe("truncated");
});

test("both folds are sequence-ordered, not array-ordered", () => {
  const reversed = [...fixtureScenarios.liveTextRich].reverse();
  expect(foldChrome(reversed)).toEqual(foldChrome(fixtureScenarios.liveTextRich));
  expect(foldAssist(reversed)).toEqual(foldAssist(fixtureScenarios.liveTextRich));
});

test("terminal failure carries its code in chrome", () => {
  const chrome = foldChrome(fixtureScenarios.providerFailed);
  expect(chrome.stage).toBe("failed");
  expect(chrome.failureCode).toBe("PROVIDER_SETUP_FAILED");
});

test("tool history selects from kit state with derived origins", () => {
  const history = selectToolHistory(foldAssist(fixtureScenarios.liveTextRich));
  expect(history.map((entry) => entry.execution.executionId)).toEqual([
    "tx_ctx_1",
    "tx_policy_1",
  ]);
  // tx_policy_1 also rides the reactive answer; tx_ctx_1 does not.
  expect(history.map((entry) => entry.origin)).toEqual(["proactive", "reactive"]);
  expect(history[0]?.occurredAt).toBeTruthy();
});

test("workflow and gates land in kit state from their own events", () => {
  const assist = foldAssist(fixtureScenarios.workflowAndGates);
  expect(assist.workflow?.workflowDisplayName).toBe("Card Decline SOP");
  expect(Object.keys(assist.pendingGates)).toEqual(["gate_docs_1"]);
  expect(assist.blackboard.claim_number).toBe("C-1042");
});

test("translations key by messageId for the transcript join", () => {
  const assist = foldAssist(fixtureScenarios.liveTranslation);
  const chrome = foldChrome(fixtureScenarios.liveTranslation);
  expect(assist.translations?.msg_es_1?.translatedText).toMatch(/declined at the pharmacy/);
  expect(assist.translations?.msg_en_1?.targetLanguage).toBe("es");
  // The third turn has no translation yet — the transcript runtime
  // renders it as pending once any translation has arrived (A4 §3).
  expect(chrome.transcript).toHaveLength(3);
  expect(assist.translations?.msg_es_2).toBeUndefined();
});

test("voice scenario: media keyed by kit speakers", () => {
  const chrome = foldChrome(fixtureScenarios.liveVoice);
  expect(chrome.modality).toBe("voice");
  expect(chrome.media.CALLER?.state).toBe("live");
  expect(chrome.media.ADVOCATE?.state).toBe("live");
});

test("guidance dedupes on content identity through the kit reducer", () => {
  const guidance = samplesByType.proactive_guidance;
  const other = {
    ...guidance,
    sequence: 91,
    eventId: "evt_other",
    payload: {
      ...guidance.payload,
      guidanceId: "gid_other",
      contentId: "cid_other",
      title: "Balance and pending deposit",
    },
  };
  const assist = foldAssist([samplesByType.conversation_state, guidance, other]);
  expect(assist.guidances.map((entry) => entry.title)).toEqual([
    "Balance and pending deposit",
    "Declined card: establish current facts",
  ]);
});
