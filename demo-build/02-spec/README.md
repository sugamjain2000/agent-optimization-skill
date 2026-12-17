# Requirements, design and presenter script

Complete these in order before implementing the customer demo:

1. [requirements.md](requirements.md): derive the customer requirements from
   intake and review them alongside the standing requirements. Preserve Ref numbers.
2. [design.md](design.md): map those requirements to supported behavior, content
   sources, mode and renderer. Resolve interaction assumptions before scripting.
3. [presenter.md](presenter.md): combine the requirements into the conversation,
   on-screen assistance and practical presenter actions. Review requirement
   coverage using the design's mapping before building.

The design records unresolved questions when needed. Keep each demo fact tied
to its knowledge document, live response, synthetic fixture or prepared Replay
data. Reuse that source rather than maintaining conflicting copies in instructions.

Select optional patterns from [reusable-assets](../reusable-assets/README.md)
when they support the requirements. Implement in [03-build](../03-build/README.md)
and record rehearsals in [04-review](../04-review/README.md). The presenter
script remains here and is updated after rehearsal; review does not own a
second version of it.

## Guided Q&A interview (authoring a Demo TDD)

Use this 5-question interview sequence (human-to-human or agent-driven) to produce a complete **Demo TDD** (`02-spec/presenter.md`) before generating any JSON or YAML build files:

1. **Ontology & Cartridge Run Profile (`AssistSource` × `Seating` × `Modality`)**:
   - Which primary `AssistSource` will run on stage (`replay`, `cues`, `live`, or `synthetic`)? Which fallback `supported_modes` must the cartridge carry?
   - What is the primary `Seating` (`single-player`, `paired`, `telephony`) and `Modality` (`chat`, `voice`)?
2. **Customer & CRM Opening Context**:
   - Who is calling, what account/claim/card state is shown in the left-hand CRM card, and what is the business problem?
3. **Turn-by-Turn Choreography Across the 3 Channels (`caller`, `agent`, `reactive`)**:
   - What is the ordered turn sequence across `caller` utterances, `agent` utterances, and `reactive` operator inquiries (`Ask Companion`)?
   - For each turn that triggers assistance, what is the unique single-word anchor (`word`) and the full teleprompter utterance (`prompt`)?
4. **Proactive, Workflow & Reactive Assistance Payloads**:
   - At each triggered checkpoint, which surfaces fire (`guidance.upsert`, `workflow.update`, `tool.execution` with or without `NEEDS_CONFIRMATION`, or `reactive.answer` with citations)?
   - For every guided SOP step (`sops.json`), does every entry in `required_variables` exist in the member context tool output or live dialogue (never a post-call upload receipt or non-existent claim ID), and do pure agent-delivery steps use `required_variables: []`?
5. **Off-Script & Curveball Boundaries**:
   - When running under `AssistSource = "cues"`, which reactive questions are handled deterministically by the cartridge vs. passed through to live Dialogflow/CES?

## Adversarial script review before building

Read the intake, requirements, design and presenter script together. Challenge
the proposed experience before implementing it. Use a fresh review pass whose
job is to find failures, rather than defend the draft.

| Check | Challenge the script |
|---|---|
| Customer relevance | Does the demo solve the stated customer need, or drift into a generic feature tour? Are assumptions supported by intake? |
| Requirement coverage | Does each applicable customer and standing requirement have an observable moment? Have conditional capabilities been forced into the conversation? |
| Platform truth | Is each interaction supported in the selected mode and renderer? Look for invented approvals, tool outcomes, handoffs and summary triggers. |
| Workflow gate feasibility | Can every SOP step's `required_variables` actually be collected during the call from `get_member_context` or caller speech? Ensure no step gates on post-call artifacts or uncreated claims, and agent-delivery steps use `required_variables: []`. |
| Conversation quality | Are caller questions plausible? Does the agent clarify and respond naturally, using only facts available at that point? |
| Assistance value | Does knowledge, guidance or a tool result help the agent when needed? Are sources useful and does a reactive answer follow an agent question? |
| Presenter usability | Can the presenter tell what to say, where to look and when to act? Is the outcome clear without narrating the implementation? |

Record findings in [04-review/script-review.md](../04-review/script-review.md),
with the exact script passage, affected requirement, problem and correction.
Missing required behavior, unsupported interactions, incorrect claims and broken
conversation order block implementation. Writing or pacing improvements can be
recorded as nonblocking when they do not affect correctness or presentability.
If there are no findings, name the checks performed and the supporting passages;
a bare “looks good” is not a review.

Fix blocking findings in the design and presenter script, then recheck the
changed passages and dependent moments. Record **Ready to build** only when
no blocking findings remain. Run the review again after material script changes.
This review judges the design and script; browser rehearsal still judges the
implemented experience.
