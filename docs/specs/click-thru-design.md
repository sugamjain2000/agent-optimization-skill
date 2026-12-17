# Designing a click-thru demo

Companion Replay presents an authored sequence in the Agent Assist cockpit.
The presenter can advance one beat or play the sequence with timed incoming
messages, agent draft/send phases, and a few scripted clicks or scrolls.

Use the EXEC authoring recipe (`docs/companion-replay-authoring.md` in the target repository)
for the current files, selection, and commands. The pinned Replay service owns
its schema and compilation. Change shared behavior upstream in Demo Console,
then refresh the source pin; keep the consumer's vendor copy unchanged.

## Design the scene first

Start with what the customer has already accomplished and what remains for the
human agent. Describe each visible beat and what it proves. The actual customer
conversation is shown separately as captured context; the authored continuation
does not rewrite that transcript or imply a real provider handoff.

Choose the surfaces the scene needs. Guidance, sources, workflow, tools,
replies, reactive assistance, and summary are useful when they explain the
agent's work. A story does not need to exercise every available capability.
Check the admission catalog before promising an unfamiliar field or action.

## Keep speech explicit

Only explicit caller and agent lines become transcript messages. A suggested
reply or guidance sentence stays assistance until speech is authored. Timing
controls when that content appears; it does not contain a second conversation.

The player reconstructs the canonical event prefix. Omission normally retains
earlier state, so use the supported explicit clear operation when a surface
must disappear, including `smartReplies: []`. Do not recreate the retired
frame-replacement rule in consumer code.

## Author the interaction

Keep actions sparse and directly authored. A semantic target identifies the
supported tab, disclosure, scroll area, or recorded confirmation. The shared
renderer adapter resolves that target for React or actual Google UI modules.
Do not write DOM selectors, executable scripts, or a click recorder into a pack.

The subtle Replay pill shows the readable demo name and shortened saved UUID.
Generate a UUID once for a distinct story and retain it through builds and
ordinary edits. **Next** plays one beat and pauses; **Play** continues. The
manual step-through view remains useful for inspection. Persistent highlight
rings and a progress bar are not the default presentation.

## Keep outcomes honest

A recorded tool approval reveals its authored outcome locally. Preserve one
execution identity through pending, running, and completion. Display parameters
and result previews must use an admitted authored projection. No tool card
executes a reservation, payment, or other business operation.

The terminal summary is part of the recording. End displays only summary
content already reached; it cannot manufacture a new outcome. Review the
summary wording and any changed pacing with the person owning the story.

## Verify the authored experience

Compile using the pinned consumer recipe, then rehearse both renderers. Inspect
forward and backward navigation, timing interruption, recorded approval,
Restart, demo switching, and the terminal summary. Check actual customer
context independently from scripted content.

Structural validation establishes a runnable artifact. Human review establishes
whether the scene, claims, and pacing are suitable. Keep the agent owner's
acceptance evidence, actual transport rehearsal, and Replay review distinct.
