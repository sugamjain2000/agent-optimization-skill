// M1 acceptance (migration spec): the frontend consumes
// @gecx/companion-kit as a real dependency, resolved from source via
// the vite/vitest/tsconfig aliases — no kit dist involved.
import {
  companionStateReducer,
  createInitialState,
  type CompanionEnvelopeV1,
} from "@gecx/companion-kit";

test("kit resolves from source: the reducer folds a translation envelope", () => {
  const envelope: CompanionEnvelopeV1 = {
    schemaVersion: "companion_event_v1",
    eventId: "evt_smoke_1",
    conversationId: "conv_smoke",
    sequence: 1,
    occurredAt: "2026-08-27T12:00:00Z",
    kind: "translation",
    payload: {
      type: "translation",
      messageId: "msg_smoke_1",
      originalText: "Hola",
      translatedText: "Hello",
      sourceLanguage: "es",
      targetLanguage: "en",
      authorRole: "end_user",
    },
  };

  const state = companionStateReducer(createInitialState("conv_smoke"), envelope);
  expect(state.translations?.["msg_smoke_1"]?.translatedText).toBe("Hello");
  expect(state.lastSequence).toBe(1);
});
