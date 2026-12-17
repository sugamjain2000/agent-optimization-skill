# Build a Companion Replay

Implement the reviewed [presenter script](../../02-spec/presenter.md), derived
from the demo's [requirements and design](../../02-spec/README.md).
This folder is the editable customer build. The neutral `replay-01/`
opens and plays before any customer content is added; its placeholder is a
technical scaffold, not an approved customer narrative. Keep the scaffold when
cloning the repo; replace its placeholders with the approved story.

For a complete worked path, open the
[benefits consultation example](../../demo-example/03-build/companion-replay/appointment-change/README.md).
It shows knowledge, process guidance, a workflow, tools, an agent inquiry and
summary creation in thirteen separate checkpoints, without a live backend.
The other examples are useful smaller references; contract-coverage fixtures
under `middleware/replay/tests/` are tests, not the starting customer script.

## Files to author

These are the standard filenames for every new demo. Keep them unchanged;
name each replay through its folder and manifest display name.

| File | Responsibility |
|---|---|
| `02-spec/presenter.md` | The single reviewed script, shared with live delivery when used. |
| `<replay-name>/manifest.json` | Story name, stable IDs, opening customer context, disclaimer and relative file references. |
| `frames.json` | Version 2 speech, assistance, sources, tool states and workflow transitions. This becomes the canonical recording. |
| `playback.json` | Timing and a small number of semantic interactions. It never supplies spoken words. |
| `checklist.json` (workflow builds) | One workflow with named steps and required information. Add `source.checklist` only when used. |
| `replay-library.json` | Relative story directories and the default saved Replay UUID. |

Field definitions belong to the [service contract](../../../middleware/replay/README.md#authoring-version-2)
and [admitted shapes](../../../middleware/replay/recording-shapes/README.md).
Use those contracts before adding a new format or payload field.

The [cockpit requirements](../../../docs/requirements/cockpit-presentation.md)
own presentation. In `customerCard.fields`, use separate Name, Phone, Email and ID
fields; missing values use the shared fallback. CRM content describes customer
records, not presenter instructions or demo disclaimers. Keep workflow variables
in the story even though the cockpit does not display a raw blackboard panel.
The required manifest disclaimer remains metadata; it is not a cockpit footer.

## Add another replay

Each replay is a direct child folder with `manifest.json`, `frames.json` and
`playback.json`. Rename `replay-01/` for the first customer scenario. For another
replay, copy an existing replay into a new named folder and replace its frames
from the matching presenter section. Remove copied beats, actions and workflow
files that the new requirements do not use. Keep each replay's frames and
playback alongside its own manifest.

In `replay-library.json`, `packs` lists the folder names in dropdown order:

```json
{
  "schemaVersion": 1,
  "defaultReplayId": "<UUID saved in the first replay's manifest>",
  "packs": ["appointment-change", "billing-question"]
}
```

Set a distinct `packageId`, `displayName` and `replayId` in each manifest.
Use `uuidgen | tr '[:upper:]' '[:lower:]'` once per new replay; save the result.
The library default must match an included manifest's UUID. The manifest uses
`source.frames: "frames.json"` and `presentation: "playback.json"`; keep these
JSON field names. Renaming a folder only changes its library entry and any
explicit `REPLAY_PACK` launch command; it does not change the saved UUID.

Add the matching section to `02-spec/presenter.md` and its requirement/source
mapping to `02-spec/design.md`. Validate the entire library after each addition.
For a single replay, pass its folder to `make replay-dev REPLAY_PACK=<folder>`;
`make replay-library-dev` uses the library and is the normal multi-demo launch.

## Build in this order

1. Map each customer requirement to a visible moment, its source, and the
   agent/customer response in `02-spec/design.md`. Decide what context exists at
   the opening. Keep actual virtual-agent conversation context separate from
   authored continuation and summary.
2. Edit the starter or add a replay using the procedure above. Consult worked
   examples only for the individual supported patterns needed by the design.
   Give a distinct story a new `packageId` and lowercase `replayId` from `uuidgen`.
   Save the UUID once and keep it through edits. The compiler's artifact hash
   changes with content; it is not the session selector ID.
3. Translate the reviewed presenter rows into frames, preserving their order and
   meaning. Keep `02-spec/presenter.md` as the single human-readable script;
   `frames.json` implements it and `playback.json` supplies timing/actions.
   Map presenter moments to build checkpoints in `02-spec/design.md`. For manual
   turn-by-turn delivery, use one caller or agent utterance per checkpoint.
   An agent inquiry or another purposeful action can have its own checkpoint.
   Suggested wording is not speech: only `caller` and `agent` create transcript
   messages. Omit guidance on reply-only beats to retain the current card.
4. Add only the capabilities the story needs. A workflow is the primary
   procedure view, with guidance attached to the active step. Completing a step
   activates the next one; collect its required information before marking it
   done. Check that the guidance on a transition belongs to the new step.
5. Separate knowledge from system actions. Knowledge answers cite declared
   `sources` with useful excerpts. An agent's pointed Companion inquiry comes
   before the agent uses its answer. A read-only lookup may complete directly;
   a business write has member agreement, a pending confirmation, then a result.
   Pending and completed tool frames reuse the same `ref`. Use the admitted
   `authored-tool` / `authored-confirmed-tool` display patterns for fictional
   inputs and `resultPreview`; these never call a real tool.
6. Add timing last. `Next` plays one beat and pauses; `Play` continues. Agent
   speech gets draft, Send and transcript phases automatically. Use typed `tab`,
   `expand`, `scroll`, `approve` and `create-summary` actions, never recorded clicks,
   DOM selectors or executable code. Place `approve` at the start of its result
   beat. Open Summary while empty, then put `create-summary` before a later
   summary event in that beat. Do not claim a summary was written to a record.
   Put each interaction where its target is visible. Earlier cues retain
   inspection state without repeating the gesture on later checkpoints.
   A sources cue opens a disclosure or focuses citations already visible
   beneath a reactive answer, depending on the renderer.
7. Add the story to `replay-library.json`, select its UUID as the default if
   appropriate, and validate the whole library. Rebuild frontend changes;
   restart the Replay service after story edits.

`highlight` is the schema's existing name for a checkpoint's attention target.
Choose the surface the presenter needs at that moment. It is not a separate
highlights deliverable or a requirement to add more demo capabilities.

## Validate and rehearse

Run from the repository root:

```sh
make replay-validate
make replay-build
make replay-library-dev
```

Open `http://127.0.0.1:8182/replay.html`. For the worked example, pass
`BUILD_DIR=demo-build/demo-example/03-build` to all three commands.
For a single story use `make replay-dev REPLAY_PACK=<story-directory>`.
`front-end/demo.toml` controls Custom UI versus Google UI modules and whether
switching is available. Google modules require their CDN; Replay uses no live
provider configuration. Full-console development instead uses `make dev-backend`
and `make dev-frontend` with the same build directory.

Review every Next checkpoint, then Play, Back, Restart, renderer switching and
story switching. Read the source excerpt, inspect tool history, watch the agent
composer, and verify that agreement precedes the result and spoken confirmation.
Check that rewind removes future results and summary. Test the actual demo viewport;
compilation cannot prove that a source, workflow or action is visible.

Use [the review checklist](../../04-review/replay.md) to record the candidate and
results. `make acceptance-replay-presentation` rehearses the repository's examples,
not a newly authored customer story. Adapt a browser test to the customer story or
walk it with the presenter. A passing example suite does not accept customer content.

## What belongs outside this story

Shared fixes go in root `frontend/` or `middleware/replay/`, with a regression
check and an example before downstream import. Merge any isolated source fix back
into the template working branch; a consumer pin alone does not update this clone.
Do not patch vendored code in a customer repo.

Customer CRM layouts and dynamic context belong to the front-end host. Use the
existing `customerPanel` and `controlsContainer` player slots for a custom screen
pop and header controls. Derive a displayed update from the current playback
prefix and its successful tool result (`toolExecutions[].action` identifies the
operation); rewind must restore the prior value. Keep the original receipt intact.
Do not add customer patient schemas or business write APIs to Replay to draw a panel.
