# Voice media reliability

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

Shared voice ingress, paired playback, interim transcript rendering, and presenter/paired reconnection. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code. Runtime stage: local candidate build; no cloud release.
Any listening or live-provider acceptance remains separate evidence.

---

## Summary

Keep voice connected while the second leg starts, render both speakers' interim text, play peer audio at the device's rate, and recover retryable socket interruptions automatically. Shed stale queued audio under overload instead of ending the call.

**Re-baselined 2026-09-16 for the UIM connector transport merge.** This spec
predates `CallRecord.audioTransport` and the `[surface]`/`gecx:*` composition
in [uim-connector-transport](uim-connector-transport.md). The selected product
promises below are unchanged; their transport reading is now:

- "Paired" rows mean the `paired_browser` transport — the two-browser paired
  host with Caller and Agent seats. Peer playback applies to the browser
  socket each seat's peer audio actually arrives on.
- The standalone presenter path is `browser_microphone`: one browser, two BiDi
  legs, one microphone routed to one participant stream. Interim-text,
  reconnect, and shed promises apply to it; there is no peer seat, so the
  playback row is paired-only as written.
- A committed `twilio_phone` call has **no browser media socket**: socket
  reconnect, browser playback, and browser-side interim rows do not apply to
  its phone leg, and the presenter host must not open media resources for it.
- Manual reconnect operates through the transport the committed call record
  carries. On `transport = "chooser"` surfaces the chooser only selects the
  transport at call start; reconnect itself must not resurrect a different
  transport or reopen browser media for a phone call.

---

## Assumptions

1. The connecting-state rejection is in `calls/repository.py` and `provider_events/application.py`; the provider reader turns it into a media failure. The backend audit reproduces the policy failure.
2. `frontend/src/media/worklets/playback.worklet.ts` renders received samples directly at the device rate. Incoming peer audio is 16 kHz, so playback needs stateful rate conversion.
3. Firestore reads are synchronous behind the repository interface. Moving calls off the audio event loop must preserve controller and stream-generation checks.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `21-early-output-kept-while-connecting` | Code | While a voice call is connecting, when Google returns a transcript or suggestion for a leg, the gateway shall keep it and shall not close that participant's media | A synthetic test sends a final transcript before the second leg connects; media stays open and the transcript is recorded once | `test_final_transcript_while_connecting_is_accepted_and_recorded_once` (`tests/test_media_bidi_ingress.py`) passes |
| `26-firestore-mode-reads-off-event-loop` | Code | While the gateway runs in Firestore mode, the media path shall not perform blocking reads on the event loop | Authority and call reads in the audio and response handlers run off the loop | `test_media_continuous_authority.py` blocked-read tests pass: the loop stays responsive and stale results are refused |
| `35-paired-seats-show-interim-text` | Code | While a paired voice call is live, each seat shall show both speakers' interim transcript text | The paired host renders per-speaker interim rows settled by server identity | `useVoiceCall.test.tsx` "renders interleaved interim and final transcript rows for both speakers, settled by identity" passes |
| `41-paired-playback-at-device-rate` | Code | When a paired seat plays the peer's audio, the console shall resample the 16 kHz frames to the audio device's rate | A resampler test covers 44.1 and 48 kHz output with no drift across frames; playback on a 48 kHz device sounds at normal pitch | `pcm.test.ts` `PeerPlaybackResampler` cases pass at 44.1/48 kHz with no drift and chunk-boundary identity; the 48 kHz listening clause stays unverified — on-demand evidence |
| `42-voice-media-reconnects-automatically` | Code | If a voice media socket closes with a retryable cause or is replaced, then the console shall reconnect automatically with bounded backoff before asking the presenter to reconnect | A retryable close and the scheduled replacement reconnect without a click; the close code names the cause; the button appears only after the backoff is exhausted | Fake-clock tests pass in `usePresenterVoiceCall.test.tsx` and `useVoiceCall.test.tsx`: retryable close and scheduled replacement reconnect without a click, backoff exhausts to the manual control, attempts reset on ready/live, timers cancel on terminal/takeover, nonretryable codes do not retry; `closeMessage` names each close-code cause |
| `43-media-overload-sheds-audio` | Code | When the provider audio queue is full, the gateway shall drop the oldest queued audio and record it instead of closing the media socket | A full queue keeps the socket open and records the shed amount | `test_full_provider_stream_queue_sheds_oldest_frame_and_records_it`, `test_bounded_pcm_queue_sheds_oldest_frames_to_fit`, `test_full_provider_queue_sheds_oldest_audio_and_keeps_socket_open`, `test_full_peer_queue_sheds_oldest_audio_and_keeps_socket_open`, and `test_presenter_full_provider_queue_sheds_oldest_audio` pass |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**Early ingress.** Adjust the call delivery policy in
`middleware/gateway/src/companion_gateway/calls/repository.py` and
`provider_events/application.py` to accept valid output from an authenticated,
bound leg while connecting. Keep terminal-call drops, identity validation, and
audience filtering. One accepted final remains one transcript event after the
second leg becomes ready.

**Storage reads.** In `media/service.py`, execute authority and call reads via
the existing blocking-work boundary. Recheck the connection generation when
the read returns; stale reads cannot authorize a replaced socket. Use this for
both frame handling and provider response handling, including interim output.

**Playback.** Keep the wire rate at 16 kHz. Add stateful resampling before samples
enter the device-rate playback buffer in `VoiceMediaResources.ts` or
`worklets/playback.worklet.ts`; carry fractional position across frames.
Size jitter-buffer duration calculations in the rate they actually store.
Clear conversion state when playback is cleared or a connection is disposed.

**Interim rows.** Bring the presenter's per-speaker provisional transcript
model into `useVoiceCall.ts` and `PairedCallExperience.tsx`. Match final
messages by server identity; do not copy the pilot's text-based deduplication
or persist interim text as final events.

**Reconnect.** Let the presenter and paired hooks own bounded automatic
recovery around their connection objects. Start with delays of 0.5, 1, 2, 4,
and 8 seconds; reset the attempt count only after the connection becomes ready.
Reuse resources only when still valid and obtain fresh connection authority as
required. Cancel timers on End, reset, takeover, or disposal. A scheduled
replacement uses the same recovery path. Preserve nonretryable authentication
and controller close codes; expose the manual reconnect control after retries
are exhausted.

**Overload.** Change the bounded provider-audio queue in
`media/provider_stream.py` to discard the oldest queued audio frame when full,
then admit the latest frame. Preserve the end-of-stream sentinel and queue
accounting. Record dropped frame count/duration, not audio or transcript
contents; queue pressure alone must not close the media socket.

---

## Invariants

1. One microphone remains bound to exactly one speaker stream.
2. Retry cannot resurrect a call that ended or lost authority.
3. Rate conversion preserves timing across frame boundaries.
4. Interim text and raw audio do not become durable Replay events.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `21-early-output-kept-while-connecting` | Connecting ingress policy | Extend `test_media_bidi_ingress.py` and provider application tests with output before the second leg is ready. |
| `26-firestore-mode-reads-off-event-loop` | Blocking-work boundary | Media authority and service tests with a blocked repository read: the event loop stays responsive and stale results are refused. |
| `35-paired-seats-show-interim-text` | Per-speaker provisional rows | Paired host tests for interleaved interim/final messages from both speakers and identity-based settlement. |
| `41-paired-playback-at-device-rate` | Stateful resampler and buffer rate | Playback tests at 44.1 and 48 kHz across many frames; on-demand listening at 48 kHz records normal pitch separately. |
| `42-voice-media-reconnects-automatically` | Hook-owned recovery | Fake-clock presenter and paired tests for retryable close, scheduled replacement, exhaustion, successful recovery, End, and takeover. |
| `43-media-overload-sheds-audio` | Oldest-frame shedding | Provider stream test fills the queue, checks newest-frame admission, drop accounting, valid shutdown, and an open socket. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
| Connecting-state provider output needed a new delivery policy (assumption 1) | The merged ingress already accepts authenticated, bound output while `connecting`, deduplicates a redelivered final by transcript identity, and keeps the media socket open; `media/service.py` admits `connecting` calls end to end | Verified with the named test `test_final_transcript_while_connecting_is_accepted_and_recorded_once`; no code change | Resolved — already met |
| Only the handler reads needed the blocking-work boundary (design: Storage reads) | The paired handler reads were already off-loop, but the presenter `require_call` authority read and the connect/announce/disconnect durable calls still ran synchronously on the event loop | Every durable call in `media/service.py` — `require_controller`, `get_call`, presenter `require_call`, and the media-generation transactions — now runs through `asyncio.to_thread`; the presenter path rechecks the live registration when the read returns | Resolved |
| Shedding lived in `media/provider_stream.py` alone (design: Overload) | Queue pressure could still close the socket one layer up: `route_pcm` raised `MediaBackpressure` on the bounded registry writer queues (provider and peer), which the route turned into a `1011` close | `BoundedPcmQueue.shed_to_fit` drops the oldest frames so the newest is admitted; `AgentAssistBidiStream.send_audio` sheds instead of blocking; both record identifier-free frame/byte counts (`shed_totals`, throttled warning) and never close the socket | Resolved |
| "Paired" playback and interim rows needed no transport qualifier (pre-transport spec) | `CallRecord.audioTransport` is now authoritative: `paired_browser` is the two-browser host, `browser_microphone` the standalone presenter, and `twilio_phone` opens no browser media socket at all | Re-baselined 2026-09-16 note above states the transport reading; row 41 is explicitly paired-only; `usePresenterVoiceCall` already opens no sockets or media resources for `twilio_phone` | Resolved — flagged: row 41's peer playback is transport-specific to `paired_browser` |
| Reconnect recovery needed building | Both hooks already own bounded backoff (0.5/1/2/4/8 s), reset on ready only, share the scheduled-replacement recovery path, cancel on End/takeover/disposal, keep nonretryable close codes, and show the manual control only after exhaustion | Verified with the fake-clock hook tests; paired-side auto-retry, exhaustion, live-reset, terminal-cancel, and nonretryable coverage added to `useVoiceCall.test.tsx`; no production code change | Resolved — already met |
| Per-speaker interim rows needed porting | `useVoiceCall` keeps one provisional row per speaker settled by `transcriptId`, and `useTranscriptRuntime` renders them excluded from durable Replay events | Verified with the paired host and transcript tests; no code change | Resolved — already met |
