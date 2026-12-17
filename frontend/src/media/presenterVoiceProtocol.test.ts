import { describe, expect, it } from "vitest";

import {
  createPresenterMediaSocketUrl,
  decodePresenterServerControl,
  presenterSpeakSet,
} from "./presenterVoiceProtocol";

describe("presenter voice protocol", () => {
  it("uses a purpose-separated role path without adding role to controls", () => {
    expect(createPresenterMediaSocketUrl(
      "call-one",
      "agent",
      new URL("https://demo.example/console"),
    )).toBe("wss://demo.example/api/demo/presenter/calls/call-one/media/agent");
    expect(presenterSpeakSet("call-one", 4, 9, true)).toEqual({
      active: true,
      callId: "call-one",
      generation: 4,
      routeSequence: 9,
      schemaVersion: "media_protocol_v1",
      type: "presenter.speak.set",
    });
  });

  it("strictly decodes presenter routing acknowledgements", () => {
    expect(decodePresenterServerControl(JSON.stringify({
      activeRole: "caller",
      callId: "call-one",
      generation: 2,
      routeSequence: 7,
      schemaVersion: "media_protocol_v1",
      type: "presenter.speak.state",
    }))).toMatchObject({ activeRole: "caller", routeSequence: 7 });

    expect(() => decodePresenterServerControl(JSON.stringify({
      activeRole: "caller",
      callId: "call-one",
      generation: 2,
      role: "caller",
      routeSequence: 7,
      schemaVersion: "media_protocol_v1",
      type: "presenter.speak.state",
    }))).toThrow(/shape/i);

    expect(() => decodePresenterServerControl(JSON.stringify({
      activeRole: null,
      callId: "call-one",
      generation: 2,
      routeSequence: Number.MAX_SAFE_INTEGER + 1,
      schemaVersion: "media_protocol_v1",
      type: "presenter.speak.state",
    }))).toThrow(/state/i);
    expect(() => presenterSpeakSet(
      "call-one",
      2,
      Number.MAX_SAFE_INTEGER + 1,
      true,
    )).toThrow(/safe integer/i);
  });
});
