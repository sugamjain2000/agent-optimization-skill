# Benefits consultation Replay review

## Acceptance result — 2026-09-09

Accepted for local fictional Replay in Custom UI and Google UI modules. The
reviewed source, test results and screenshots are committed together. Identify
the baseline with `git log -1 --format=%h -- demo-build/demo-example/04-review/replay.md`.

- Replay UUID: `30380264-3005-4c2e-8d6d-082e4c145bd7`.
- Compiled artifact: `af0a7c39676877172df48fdeb6ef9198cd723c31bb4b2e4b1d19c236e17b4a8a`.
- `make ci`: passed, including lint, types, unit tests, export checks,
  headless Companion smoke and production build.
- `make acceptance-replay-presentation`: all five browser tests passed.
  The consultation ran at 1440×900 in both renderers; card replacement and
  delivery references ran at 1280×720. The Google runs loaded the actual CDN.
- `make replay-validate BUILD_DIR=demo-build/demo-example/03-build`: all three
  library entries validated; the consultation compiled to 42 events and 13 checkpoints.
- Presenter reconciliation: all 12 spoken turns match `frames.json` in order;
  the private Companion inquiry matches too.

| Requirement | Reviewed experience | Result |
|---|---|---|
| R1: process | Policy source opens before the scoped explanation; the answer affects only this consultation. | Pass |
| R2: preparation | Agent inquiry and sourced response precede the spoken preparation answer. | Pass |
| R3: lookup | Availability is displayed before the Friday offer. | Pass |
| R4: confirmation | Agreement and pending preview precede approval, returned result and spoken confirmation; React approval is in the viewport during execution. | Pass |
| R5: workflow | The four-step procedure remains available with current guidance. Google uses the persistent host strip above native guidance. | Pass |
| R6: summary | Summary opens empty, then the scripted creation displays the established outcome. Rewind removes future summary and closing turns. | Pass |

Browser checks also covered Play/Pause, manual advancement, Back, Restart,
renderer changes during a draft, stable UUID selection across demos, keyboard
controls and reduced motion. The reference tests observed no unexpected page
errors or disallowed network requests; Replay used read-only local API requests.

Rehearsal fixed three concrete gaps: Google workflow progress needed a persistent
host view; retained actions were being repeated after their target disappeared;
and React's reactive citations needed to be recognized as an already visible
source target. Missing current interaction targets still fail visibly.

## Not established by this review

Hosted application packaging and deployment still need implementation. Full live
resource provisioning and real provider behavior need their own configuration
and acceptance; the local YAML sync supports the documented guidance subset.
Comparison with Ascension's final committed Replay remains separate, pending
that source review. None of these claims is implied by this local acceptance.

## Repeat the rehearsal

Use [R1–R6](../02-spec/replay.md) as the acceptance map and the
[presenter script](../02-spec/presenter.md)
for expected words. Start before checkpoint 1, with an empty summary.

1. Advance 1–4 individually. Inspect the current workflow and persistent guidance.
2. At 5–7, open the source, inspect the Companion inquiry, then hear its use in the reply.
3. At 8–9, inspect the completed availability lookup in Tool history and the offered time.
4. At 10, inspect member agreement and the pending change. At 11, watch confirmation,
   result and the agent reply in that order. Back must restore the pending state.
5. At 12, Summary is empty. At 13, watch Create summary and read the result.
6. Restart, use Play/Pause and switch renderer mid-story. Select another demo in
   Options and return; the story should begin cleanly with its stable UUID.

`make acceptance-replay-presentation` exercises the worked Replay and the two
smaller references against the actual Google CDN. The local compiler checks
all three with `make replay-validate BUILD_DIR=demo-build/demo-example/03-build`.
These demonstrate authored playback, not live provider or appointment behavior.
Record a customer's own review using the fresh `demo-build/04-review/replay.md`.
