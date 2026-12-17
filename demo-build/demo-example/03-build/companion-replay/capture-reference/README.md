# Companion Replay authoring reference

This customer-neutral pack is a complete example of the six capture-derived
[recording shapes](../../../../../middleware/replay/recording-shapes/README.md). Its seven beats use
fictional prose and produce a scripted canonical recording. The visible tool
outcome is a preview; the pack performs no lookup, order, or provider handoff.

## Files

| File | Purpose |
|---|---|
| [manifest.json](manifest.json) | Pack identity, display context, disclaimer, and pack-relative source paths. |
| [frames.json](frames.json) | Version 2 authored frames compiled to canonical events and checkpoints. |
| [checklist.json](checklist.json) | Stable checklist and step identities used by the workflow-start beat. |

Runtime playback reads the compiled recording. The pack manifest uses
`source.kind: authored`; importing a recording uses `source.kind: recording`
with a relative `recording` path instead.
Imports must preserve the exact bytes of a catalog-reviewed capture. Modified
or new recordings need review and admission before playback; custom story
content uses the authored path and the catalog’s admitted shapes and contracts.

From the repository root, validate this pack and its source references:

```bash
uv run --project middleware/replay companion-replay \
  --pack demo-build/demo-example/03-build/companion-replay/capture-reference \
  --catalog middleware/replay/recording-shapes/catalog.json \
  --contract-root middleware/gateway/src --check --check-story
```

The baseline compiles to 13 canonical events and seven checkpoints. This command
performs local validation and does not contact a provider.

## Write a story

Follow [Create a new click-through story](../../../../../docs/guides/companion-replay.md#create-a-new-click-through-story)
for the copy, edit, validate and rehearsal procedure. This baseline deliberately
keeps its initial workflow and seven checkpoints. The
[coverage pack](../../../../../middleware/replay/tests/fixtures/capability-coverage/README.md) demonstrates progression,
variables, reactive exchanges, sources, reply clearing, sentiment and notices.
The [service field reference](../../../../../middleware/replay/README.md#authoring-version-2)
owns the current authoring contract.

## Add a capability

Do not add catalog fields to bypass compiler validation. The
[pinned source index](../../../../../middleware/replay/recording-shapes/source-index.json)
lists source pointers. Captured shapes and pinned source
contracts have separate admission records; synthetic fixtures do not grant
admission. Guidance-bound recorded approvals are supported; initial reactive
confirmed-tool attachments remain unsupported.

Use safe fictional content in new packs. Do not copy diagnostic customer names,
provider resource paths, raw tool arguments/results, or credentials from
historical fixtures or spike captures.
