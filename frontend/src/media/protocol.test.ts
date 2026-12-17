import { describe, expect, it } from "vitest";

import {
  createMediaSocketUrl,
  decodeServerControl,
  mediaHello,
} from "./protocol";

describe("media_protocol_v1 browser boundary", () => {
  it("derives only a same-origin media URL", () => {
    expect(
      createMediaSocketUrl("call opaque/id", new URL("https://pilot.example/t/acme/i/instance-1/caller")),
    ).toBe("wss://pilot.example/api/v1/calls/call%20opaque%2Fid/media");
    expect(
      createMediaSocketUrl("call-one", new URL("http://localhost:5173/t/local/i/instance-1/caller")),
    ).toBe("ws://localhost:5173/api/v1/calls/call-one/media");
    expect(() =>
      createMediaSocketUrl("call-one", new URL("http://pilot.example/t/acme/i/instance-1/caller")),
    ).toThrow(/secure same-origin/i);
  });

  it("builds the authority handshake without role, tenant, or provider identifiers", () => {
    const value = mediaHello({
      clientVersion: "local-development",
      controllerEpoch: 2,
      controllerId: "controller-one",
      lastSequence: 7,
      mediaSessionId: "0123456789abcdef",
    });

    expect(value).toEqual({
      clientVersion: "local-development",
      controllerEpoch: 2,
      controllerId: "controller-one",
      lastSequence: 7,
      mediaSessionId: "0123456789abcdef",
      schemaVersion: "media_protocol_v1",
      type: "hello",
    });
    expect(value).not.toHaveProperty("role");
    expect(value).not.toHaveProperty("tenantId");
  });

  it.each([
    {
      callId: "call-one",
      generation: 2,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    },
    {
      callId: "call-one",
      connection: "live",
      generation: 2,
      muted: false,
      role: "agent",
      schemaVersion: "media_protocol_v1",
      type: "peer.state",
    },
    {
      callId: "call-one",
      generation: 2,
      role: "caller",
      schemaVersion: "media_protocol_v1",
      text: "Provisional words",
      transcriptId: "voice-transcript-00000001",
      type: "transcript.interim",
    },
    {
      callId: "call-one",
      schemaVersion: "media_protocol_v1",
      state: "complete",
      type: "call.terminal",
    },
  ])("decodes strict supported control $type", (control) => {
    expect(decodeServerControl(JSON.stringify(control))).toEqual(control);
  });

  it.each([
    "not json",
    JSON.stringify({ type: "call.active", schemaVersion: "media_protocol_v0" }),
    JSON.stringify({
      callId: "call-one",
      generation: 2,
      injected: true,
      schemaVersion: "media_protocol_v1",
      type: "call.active",
    }),
    JSON.stringify({
      callId: "call-one",
      generation: 2,
      schemaVersion: "media_protocol_v1",
      type: "translation.audio",
    }),
  ])("fails closed on malformed or unknown controls", (value) => {
    expect(() => decodeServerControl(value)).toThrow(/media control/i);
  });
});
