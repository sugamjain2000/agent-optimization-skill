# Reactive Companion research

Archived live probes behind [`docs/research/reactive-copilot-spike.md`](../reactive-copilot-spike.md).
Every finding in that document was produced by one of these, against
`losoya-demo-1` / `us` with ADC. The live Optum pilot was not touched.

These probes retain the original fixed research targets and resource-creation
behavior. They are not part of the current demo build or test commands. Use
the maintained provider contract and live build guidance for new work.

`probe.py` is the shared client: ADC token, one REST helper, conversation and
participant creation, `reactive()` for one query, and `ask()` which submits a
reactive turn and waits for its answer on the Pub/Sub feed. Note `pull_once()`
rather than a drain-until-empty loop — a plain Pub/Sub `pull` long-polls, which
is what made this harness report 22–29s for answers that publish in under two
seconds.

| File | Question it settled |
|---|---|
| `e0_inspect.py` | What the twin stack is configured with |
| `e1_human_only.py` | A `HUMAN_AGENT`-only conversation is accepted |
| `e2_create_notools.py`, `e2b_notools_reactive.py` | A tools-free companion still returns an empty inline body — tools were never the blocker |
| `e4_reactive_push.py`, `e4b_capture.py` | The answer arrives over Pub/Sub, correlated by `answerRecord` |
| `e5_notools_with_topic.py` | A notification topic is what was missing |
| `e6_context.py`, `e7_transcript.py` | Context carries; the transcript stays empty |
| `e8_context_injection.py` | `ingestContextReferences` is ignored; a transcript message is used |
| `e9_datastore_agent.py` | `dataStoreAgent` does not feed reactive |
| `e10_reactive_tools.py`, `e12_confirm_gate.py` | Reactive tools run, and the confirm→execute loop closes |
| `e11_lifecycle.py` | Thread isolation, completed conversations, `NEEDS_CONFIRMATION` reactively |
| `e13_long_thread.py`, `e16_context_reliability.py`, `e17_memory_denial.py`, `e18_recall_race.py`, `e19_transcript_vs_chat.py` | When recall holds and when it does not |
| `e14_latency.py`, `e15_latency_tools.py` | Real latency, measured from `publishTime` |
| `p1`–`p6` | The undocumented `companionAgents` surface: mutable fields, skill-config shape, what a create body keeps |
| `ui-probe.html` | `disabled-features` cannot reduce Google's widget to its chat half — open it in any browser, no backend needed |

Spike resources, safe to delete: companion `NTgzNTY3OTk1NDY1MzY3NTUz`
("Reactive-only Copilot 3"), profile `lIokoUNETk-qn2ZDHjQasg`
("reactive-copilot-3"), subscription `suggestions-2-probe-b`.
