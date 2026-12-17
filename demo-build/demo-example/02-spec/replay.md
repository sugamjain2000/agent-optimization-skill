# Agent Assist Demo Requirements for: Cymbal Health — Benefits consultation

## Demo Build Status

- **Built:** Authored Replay with 13 checkpoints; reviewed in Custom UI and Google UI modules. See the [acceptance result](../04-review/replay.md).
- **Build commit:** Committed with the acceptance result; run `git log -1 --format=%h -- demo-build/demo-example/04-review/replay.md` to identify this baseline.

## Customer requirements

| Ref | Title | EARS requirement | Acceptance conditions |
|---|---|---|---|
| R1 | Explain the process | WHEN Riley asks whether moving the consultation affects other appointments, Agent Assist SHALL present the consultation policy. | Checkpoints 3–4 show scoped guidance and the agent explains that only this consultation changes. |
| R2 | Ground the preparation answer | WHEN Riley asks about documents, Agent Assist SHALL show the fictional consultation source and answer the agent's pointed preparation question. | At 5–7 the source says no uploads are required; the inquiry and answer precede the agent's reply. |
| R3 | Use an operational lookup | WHEN Riley asks for Friday morning, Agent Assist SHALL show available consultation times. | At 8–9 the read-only result offers Friday 09:30 before the agent offers it; no write is pending yet. |
| R4 | Confirm a requested change | WHEN Riley agrees to Friday 09:30, Agent Assist SHALL present the change for confirmation and its result before the agent confirms it. | At 10–11 one execution identity spans pending and completed; the recorded approval precedes the result and speech. |
| R5 | Track the procedure | WHILE the agent handles the request, Agent Assist SHALL show the current step and relevant guidance in one workflow. | Four steps remain visible; completed work is retained; guidance from a previous step does not masquerade as the new instruction. |
| R6 | Review the closing summary | WHEN the conversation closes, Agent Assist SHALL let the agent create and review a summary of the established outcome. | Summary opens empty at 12; 13 visibly creates it and shows the agreed time and returned result. No chart or external record write is claimed. |

The shared [standing requirements](../../02-spec/requirements.md) cover knowledge,
process guidance, tool calling, workflows and reactive Companion. These rows make
them specific; the example does not add another competing set of standing rules.

## Design

All build inputs live in [the appointment-change story](../03-build/companion-replay/appointment-change/README.md).
`frames.json` owns fictional policy excerpts, utterances, guidance and displayed
tool outcomes from [the presenter script](presenter.md). `checklist.json`
owns the four-step procedure; `playback.json` owns timing and only five
interactions. No live YAML or CES tool app is required to play this build.

Use one spoken turn per frame; preserve guidance by omission on reply frames.
The initial request is collected before the first step completes. Policy review
completes before availability work; the change completes only after agreement
and its returned result. Only the appointment change is confirmation-gated.

The default CRM contains authored opening context. An EXEC host may supply a real
captured context separately through its customer-panel slot; this must not change
the story bytes or the authored summary. Customer-specific screen-pop fields and
call controls belong to that host, not the shared Replay schema.

## Renderer behavior

Custom UI displays guidance within the active workflow. Google UI modules display
native guidance and reactive content with host supplements for workflow progress,
sources and summary. The host workflow remains visible during timed playback;
this is a console augmentation, not a claim that Google's guidance card draws
all workflow steps. Both renderers must pass the same outcome and sequence checks.
