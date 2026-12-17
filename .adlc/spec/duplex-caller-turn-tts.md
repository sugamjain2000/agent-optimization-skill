---
state: active
area: stage-and-voice
surfaces: [frontend, backend]
owns:
  - solo-presenter duplex caller-turn TTS synthesis
  - 16 kHz LINEAR16 END_USER BiDi stream injection
  - PresenterVoiceComposer caller cue playback controls
related:
  - voice-conversation-runtime
  - presenter-turn-delivery
  - companion-workflows-and-uim-delivery
code:
  - middleware/gateway/src/companion_gateway/voice/
  - frontend/src/cockpit/transcript/PresenterVoiceComposer.tsx
---

# Solo-presenter duplex caller-turn TTS injection

## Problem and outcome

During a live solo-presenter browser voice demo, speaking both the Caller and
Agent roles into one physical microphone blurs participant separation. Solo
presenters need one-click scripted Caller playback in a distinct voice (`Charon`)
that feeds real 16 kHz PCM audio into the Dialogflow `END_USER`
`BidiStreamingAnalyzeContent` stream while playing audibly in the browser, leaving
the presenter's physical microphone dedicated to the `HUMAN_AGENT` role (`AADC-004`).

## Requirements

### Live-call readiness gating in `PresenterVoiceComposer`

As a solo presenter, I want caller-turn audio controls available only when the
live voice call can actually ingest and play audio.

- Replay sessions never mount live two-mic voice or caller-turn synthesis
  controls, and UIM opens with its assistant view expanded.
- On a live voice call, the caller-turn playback trigger stays disabled until the
  Dialogflow conversation, caller participant, browser microphone, and presenter
  voice WebSocket are all ready.
- While synthesized caller audio plays, the presenter microphone auto-mutes to
  prevent acoustic bleed and switches back to the `Agent` role upon completion.

### Cascading global TTS synthesis and Python 3.13 resampling

As an operator running on Python 3.13, I want resilient low-latency caller speech
synthesis without deprecated standard-library audio modules.

- `POST /api/v1/voice/caller-turn-audio` synthesizes caller speech on
  `location="global"` with voice `Charon` using Vertex AI `gemini-3.8-flash-tts`,
  cascading on error to `gemini-3.8-flash-lite-tts` and Cloud Text-to-Speech
  `en-US-Chirp3-HD-Charon` (or matching `<lang>-Chirp3-HD-Charon`).
- When upstream returns 24 kHz PCM, the gateway downsamples to 16 kHz signed
  16-bit `LINEAR16` mono PCM using pure stdlib `array('h')` interpolation (never
  importing removed `audioop`).
- The gateway paces `3,200`-byte (`100 ms`) 16 kHz PCM chunks plus trailing
  silence into the active `END_USER` `BidiStreamingAnalyzeContent` stream, rotates
  the caller recognizer stream cleanly, and returns a 16 kHz WAV payload for
  browser `AudioContext` playback.

## Constraints and non-goals

- **Zero `audioop` imports:** Python 3.13 removed `audioop`; PCM resampling uses
  stdlib `array('h')` and `struct` only.
- **Global Gemini 3.x TTS models only:** Legacy Gemini 1.x, 2.0, and 2.5 model
  literals are blocked by `check_model_hygiene.py`.
- **Two-browser paired voice preserved:** Paired Caller and Agent rooms continue
  streaming each participant's real browser microphone independently.

## Decisions

| Decision | Choice | Why | Revisit when / Settled by |
|---|---|---|---|
| Caller TTS cascade | `gemini-3.8-flash-tts` -> `lite-tts` -> `Chirp3-HD-Charon` | Natural caller prosody with deterministic GA fallback | Newer global TTS GA; Bobby |
| 24 kHz to 16 kHz resampler | Stdlib `array('h')` linear resampling | Python 3.13 compatibility with zero C-extension deps | Native 16 kHz Gemini TTS; Bobby |
| Host control surface | Integrated in `PresenterVoiceComposer.tsx` | Preserves standalone presenter workflow without paired regressions | Multi-track timeline host; Bobby |

## Acceptance criteria

1. Replay hides live voice synthesis controls; live solo voice keeps caller-turn
   playback disabled until conversation, mic, and WebSocket readiness succeed.
2. Calling `POST /api/v1/voice/caller-turn-audio` synthesizes `Charon` speech on
   `location="global"` via the three-tier cascade, resamples to 16 kHz `LINEAR16`
   without `audioop`, feeds `3,200`-byte chunks plus trailing silence into
   `END_USER` BiDi STT, and rotates the stream.
3. Browser playback mutes the presenter mic during caller audio, advances the
   caller cue cursor, and restores the active mic route to `Agent` afterward.
