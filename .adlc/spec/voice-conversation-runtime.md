# Voice conversation runtime

Scope update, 2026-08-28: retain this one-presenter microphone interaction.
The proposed [BFF extraction](optum-companion-bff-extraction.md) supplies shared
media/provider internals and adds a separate authorized paired-audio path for
the [single-room host](single-room-customer-leave-behind.md). Two browsers are
an additional experience, not a new requirement for standalone demos.

## Outcome

One demoer completes a real Agent Assist voice conversation from one browser
without a second participant browser, telephony, or a virtual agent.

## Interaction model

The console uses one microphone and two mutually exclusive press-to-talk
controls:

- **Speak as Caller** routes microphone audio only to the customer participant
  stream.
- **Speak as Agent** routes microphone audio only to the human-agent participant
  stream.

The controls cannot be active simultaneously. Releasing either control stops
routing audio to that participant without ending the call. The UI always shows
which participant, if any, currently owns the microphone.

An optional prerecorded synthetic audio source may be added later, but it
cannot replace live microphone proof for the first accepted voice release.

## Media contract

- The browser requests microphone permission only after the demoer selects
  Voice and starts the call.
- One prepared microphone stream feeds the selected participant path.
- The backend owns two Agent Assist BiDi streams inside the same provider
  conversation, one per participant role.
- Audio format, sample rate, channel count, framing, and flow-control limits are
  explicit and validated before provider transmission.
- Interim and final transcripts remain distinct. Final transcript revisions do
  not duplicate prior final turns.
- Guidance and other Agent Assist output uses the same typed event contract as
  text.
- Muting, page visibility loss, WebSocket failure, provider stream failure,
  microphone revocation, and End each produce explicit UI state.

## Recovery

- A transient browser-media disconnect may reconnect to the same in-process
  call within a bounded window while the provider conversation remains valid;
  the disconnected participant BiDi stream and media generation are replaced.
- A provider stream failure fails voice input for that participant and does not
  silently fall back to text.
- A server restart terminates the voice call. The UI explains the terminal
  state and allows Reset.
- End closes both media paths and both provider streams idempotently.
- No microphone track survives End, Reset, route change, or component unmount.

## Voice acceptance

A passing live run proves:

- one browser acquires one microphone;
- Caller press-to-talk produces Caller transcript only;
- Agent press-to-talk produces Agent transcript only;
- the two controls cannot transmit concurrently;
- Agent Assist emits guidance, transcription, or an explicit typed no-result
  for the live conversation;
- reactive and summary surfaces remain available where the configured profile
  supports them;
- microphone revocation and one forced media disconnect fail visibly and
  recover or terminate according to contract;
- End releases microphone, WebSocket, provider streams, and local state; and
- a subsequent text or voice call starts without restarting the service.

Human audio quality remains a manual acceptance item separate from automated
protocol and lifecycle tests.

## Accepted hermetic evidence

The local installed-Chrome gate now proves the one-presenter interaction with
Chrome's fake microphone against the real FastAPI, React, media, authority, and
synthetic-provider graph. It covers role-isolated routing, release silence,
guidance delivery, takeover fencing, forced provider-leg recovery, terminal
cleanup, and a fresh repeat call. The paired text, paired voice, and protected
presenter text browser gates remain green alongside it.

This closes the local protocol and lifecycle implementation. It does not
replace the remaining protected live neutral-profile rehearsal, real human
microphone/audio-quality check, hosted-origin/IAM validation, or live Agent
Assist provider evidence.
