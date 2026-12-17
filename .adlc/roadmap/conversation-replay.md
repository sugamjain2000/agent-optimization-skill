# Conversation replay with a real Companion backend

Load a full conversation script, potentially JSON, with ordered human-agent
and customer turns. One operator clicks through both sides at their own pace.
Each submitted turn reaches the real backend, and the cockpit displays the
Companion's actual guidance, answers, tools, and workflow updates. This provides
a visual way to inspect Companion behavior alongside the headless runner.

## Known constraints

- Use the shared live cockpit and its React components; no separate cockpit
  design for scripted conversations.
- The operator controls when each agent or customer turn is sent.
- Script the human conversation; Companion responses come from the configured
  backend and are not prerecorded.
- Keep existing recorded Replay available for deterministic playback. Its
  controls reveal recorded events and drive interactions in the shared UI.

## Open questions

- Choose the script format and whether turns can be edited before sending.
- Define how restart or revisiting a turn behaves with a real backend session.
