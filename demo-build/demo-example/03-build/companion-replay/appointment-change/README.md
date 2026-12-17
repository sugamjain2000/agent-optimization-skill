# Benefits consultation change

This is the full worked Replay example. Riley moves a fictional benefits
consultation and asks about preparation. There is no clinical advice or live
appointment operation. The library opens this story by default.

Start with the [brief](../../../01-intake/replay-brief.md),
[requirements and design](../../../02-spec/replay.md), and
[presenter script](../../../02-spec/presenter.md). Build files are next to this README.
The [shared authoring procedure](../../../../03-build/companion-replay/README.md)
explains how to adapt them into the fresh build folder.

| Checkpoints | Visible experience | File relationship |
|---|---|---|
| 1–4 | Member request, agent response, process question and explanation | One spoken turn per frame. Guidance persists on reply-only frames. |
| 5–7 | Preparation question, sourced agent inquiry, then the spoken answer | `sources.appointment-policy` grounds guidance and reactive answer; the workflow advances to preparation. |
| 8–9 | Read-only availability lookup, then the offered time | `authored-tool` displays a result before the agent uses it. |
| 10–11 | Member agreement, pending confirmation, approval, successful result and recap | The same `reschedule` reference spans pending/completed frames; approval is at 0 ms of checkpoint 11. |
| 12–13 | Closing check-in, empty Summary tab, customer closing, Create summary and result | The summary action at 750 ms precedes the summary event in checkpoint 13. |

From the repo root:

```sh
make replay-validate BUILD_DIR=demo-build/demo-example/03-build
make replay-build BUILD_DIR=demo-build/demo-example/03-build
make replay-library-dev BUILD_DIR=demo-build/demo-example/03-build
```

Open `http://127.0.0.1:8182/replay.html`. Next advances one turn/action; Play runs
the sequence. Options contains story selection and Assist view. Inspect the
source, tool history and summary, then rewind through the confirmation.
The [review guide](../../../04-review/replay.md) maps these checks to requirements.
