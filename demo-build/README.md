# Build an Agent Assist demo

Use the numbered stages in order. The main folders are the customer workspace;
[demo-example/](demo-example/README.md) provides reference content. Start from
the neutral build scaffold already here.

1. **Read intake.** Put the customer's script and supporting material in
   [01-intake/](01-intake/README.md). Identify needs, sources, assumptions and
   gaps. An incoming script is input to review, not the build specification.
2. **Establish requirements.** Fill the customer table in
   [02-spec/requirements.md](02-spec/requirements.md), retaining the standing
   requirements and existing Ref numbers. Resolve material ambiguities before
   writing the demonstration. Apply conditional standing requirements where
   relevant; do not add capabilities merely to exercise them.
3. **Check support and design.** Complete
   [02-spec/design.md](02-spec/design.md): select mode and renderer, map each
   required behavior to its knowledge/tool source and supported platform behavior,
   and identify opening context. Keep unsupported or unverified interactions open.
4. **Draft the presenter script.** Combine the customer requirements and
   applicable standing requirements in
   [02-spec/presenter.md](02-spec/presenter.md). Use the supported design to write
   the conversation and visible assistance. Map its moments back to the
   requirements in `design.md` and review coverage before implementation.
5. **Audit before building.** Follow the [adversarial script review](02-spec/README.md#adversarial-script-review-before-building)
   and record findings in [04-review/script-review.md](04-review/script-review.md).
   Fix blocking findings and recheck affected passages before implementation.
6. **Implement the reviewed script.** Configure [03-build/](03-build/README.md).
   Edit the neutral scaffold using the design and presenter script. Replay frames
   and timing implement that script; no second narrative is required. Use the
   examples and [reusable assets](reusable-assets/README.md) selectively.
7. **Rehearse and revise.** Walk the actual script in the chosen renderer using
   [04-review/](04-review/README.md). Check the assistance and conversation
   experience as well as build validity. Update the design, script and build
   together when rehearsal exposes a gap; rerun affected checks.
8. **Publish the reviewed build.** Follow [05-deploy/](05-deploy/README.md),
   using the reviewed candidate and its launch instructions. Fill its README
   with the target, exact launch command, review link, smoke result and rollback.
   Local launch is supported; hosted packaging still needs implementation.

## Files needed for a customer build

| Scope | Files and purpose |
|---|---|
| Every demo | Intake sources; `02-spec/requirements.md`, `design.md`, `presenter.md` (the Demo TDD); relevant `03-build/front-end/` configuration; `04-review/script-review.md` before building and completed `replay.md` or `live-conversation.md` after rehearsal; launch details in `05-deploy/README.md`. |
| Replay (`replay`) | Story manifest and `frames.json`; `playback.json` for timed/scripted playback; library entry for selection; `checklist.json` only when a workflow is used. See the [Replay build guide](03-build/companion-replay/README.md). |
| Cue Service (`cues`) | YAML cartridge bundle in `03-build/live-companion/cue-bundles/*.yaml` declaring `recommended_mode`, `supported_modes`, single-word triggers (`word`), teleprompter prompts (`prompt`), speaker channel (`caller` \| `agent` \| `reactive`), and deterministic card/workflow/tool/reactive emissions. |
| Live Companion (`live`) | Companion version and the guidance, knowledge, tools and local environment bindings needed by the design; push/readback and actual response verification. See the [live build guide](03-build/live-companion/README.md). |
| Multi-mode | All runtime modes follow the same requirements and Demo TDD (`02-spec/presenter.md`); identify any behavior differences in the design and rehearse each mode. |

## From Guided Q&A to Demo TDD to Demo Cartridge

Think of a completed `03-build/` directory as a self-contained **Demo Cartridge** that slots into the console and declares how it was meant to run using the canonical 3-axis ontology ([docs/guides/demo-configurations.md](../docs/guides/demo-configurations.md)):

- **`AssistSource`**: `replay` | `cues` | `live` | `synthetic`
- **`Seating`**: `single-player` | `paired` | `telephony`
- **`Modality`**: `chat` | `voice`

A single **Demo TDD** (`02-spec/presenter.md` produced through the [guided Q&A interview](02-spec/README.md#guided-qa-interview-authoring-a-demo-tdd)) translates directly into the three runtime slices of the cartridge without authoring the conversation twice:

1. **Replay slice (`03-build/companion-replay/`)** — compiles turns + assistance frames into a scrubbable timeline (`frames.json` / `playback.json`).
2. **Cue Service slice (`03-build/live-companion/cue-bundles/*.yaml`)** — compiles each turn's anchor keyword (`word`), speaker channel (`caller` | `agent` | `reactive`), scripted prompt (`prompt`), and emitted cards (`guidance.upsert`, `workflow.update`, `tool.execution`, `reactive.answer`), alongside cartridge metadata (`recommended_mode`, `supported_modes`).
3. **Teleprompter slice (`prompt` on `activeRules`)** — surfaces each turn's scripted `prompt` as a 1-click teleprompter chip above the Caller composer, Agent composer, or Companion Reactive Ask bar in `single-player` mode.

Runtime contracts and supported behavior are indexed in the
[platform source map](../docs/README.md). The build instructions identify the
commands; the presenter script stays focused on delivery.

## Fill the Markdown files

Replace bracketed prompts with customer-specific content; remove prompts and
unused template rows when finished. Intake produces requirements first. Then
use `design.md` to name sources, supported behavior and build locations before
writing dialogue in `presenter.md`. A requirement is ready to build when its
outcome and source are understood and its selected interaction is supported.

Keep one presenter script in `02-spec/`, with named sections for multiple demos.
Complete the relevant review file after rehearsal and the launch details in
`05-deploy/README.md` for delivery. These are the working deliverables; a separate
folder would create competing copies.
