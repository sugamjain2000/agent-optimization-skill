# Replay shape admission

The catalog keeps two kinds of admission separate:

- **Recording shapes** come from the reviewed `declined-card` export. Its
  bytes are pinned to `fa9ee4dec1fd39f2f26287b7e9df3ad99963a3c8`, SHA-256
  `107eb54bc2f7893f90d6efb5b7eb6f62bc68e4c428f6449310e3980617a38bc0`.
- **Contract shapes** come from pinned, source-confirmed Kit/module contracts
  and saved real-module observations. Exact source snapshots are packaged under
  `sources/contracts/`, with Git revisions, checksums, evidence classes and
  selectors in `catalog.json`. They establish supported authored mappings,
  not a newly captured provider conversation.

The [baseline pack](../../../demo-build/demo-example/03-build/companion-replay/capture-reference/README.md) covers six
recording-derived shapes. The [coverage pack](../tests/fixtures/capability-coverage/README.md)
exercises the richer contracts with labelled fictional content. Neither authored
pack is its own admission evidence.

Each entry identifies exact source sequences, allowed author fields, observed
fixed values, and content/identity substitutions. Substitutions are metadata;
compiler code constructs payloads and enforces the demonstrated lifecycle.
The catalog cannot activate an unimplemented mapping by adding a JSON field.

| Shape | Source sequences | Supported behavior and limits |
|---|---|---|
| `transcript` | 1, 4 | Caller and explicit spoken agent text. Guidance never becomes agent speech. |
| `guidance` | 2, 7, 11, 19 | Titled action, suggested reply, instruction bullets and condition; action state remains `NOT_STARTED`. Empty citations/questions in the capture do not admit authored populated lists. |
| `workflow-start` | 6 | Gateway-composed initial SOP, first step active and later steps not started. This recording proves only the initial state; progression is admitted separately below. |
| `readonly-tool` | 2, 3 | Provider-origin completed tool attached to guidance and repeated as telemetry. Preserve the masked result's absence and masked member input. |
| `confirmed-tool` | 11–15 | One execution identity across guidance, pending telemetry, gate, running and completed telemetry. Completion is gateway-composed. The safe result is a preview with `card_ref`, `reason`, and `status`; it does not claim a real write. |
| `summary` | 16 | The observed section keys and generator. The summary can arrive before wrap-up. |

For example, an authored guidance beat can use:

```json
{
  "title": "The agent reviews the next step",
  "highlight": "guidance",
  "guidance": {
    "title": "Review the record",
    "action": "Read the recorded issue back to the caller.",
    "reply": "Let me confirm what the record shows."
  }
}
```

Companion Replay compiles this content to a scripted recording with synthetic
identities and timestamps. Repeated semantic guidance replaces the card with
the latest delivery; the checkpoint targets that delivery. Guidance persists
until the canonical reducer replaces it or the player rewinds.

## Source-confirmed contract mappings

| Mapping | Source and boundary |
|---|---|
| Guidance questions and citations | Module decoder/source research establishes query/answer and article title/URL/snippet. Fields not drawn by the NBA template appear in a labelled host supplement. |
| Reactive question, operation, answer and optional citation | Kit inquiry/operation contract, saved real-module reactive/citation rendering and live correlation notes. Missing grounding stays absent. |
| Workflow progression and variables | Gateway-owned sequential workflow contract and live start/advance/capture-step observations. The first step can open already complete when its required variables are collected; all later transitions remain contiguous. Completion requires declared variables; state is never attributed to provider-origin workflow events. |
| Blackboard | Kit-owned variable merge semantics, rendered read-only by the host. |
| Smart reply batches | Kit-owned replace-batch semantics. An explicit canonical `[]` clears replies; omitted input retains them. The live normalizer does not infer a clear from an empty provider delivery. |
| Sentiment | Kit-owned bounded score/label contract, shown in a host supplement because the Companion module does not draw it. |
| Typed notices | Kit-owned status contract and append/seek semantics, shown by the host. |
| Authored tool display | Pinned Kit field types establish bounded text results, safe string display parameters and optional risk. Explicit authored patterns are scripted examples; captured patterns retain their original restrictions. |
| Tool failure | Source-confirmed error/result mapping and saved real-module failure rendering. Inputs stay masked, error text is bounded, and Replay does not issue a retry. |

Source checks reject altered snapshots, missing selectors, unresolved references,
wrong origins and unsupported fields. Admission cannot activate unimplemented
compiler code. Additional tool result keys, cancel/retry business outcomes or
real-write success claims are not supplied by these mappings.

Complete-recording imports still require the exact reviewed capture bytes.
Contract admission does not turn arbitrary JSON into an accepted live recording.

The [Replay compiler](../README.md) validates source hashes,
relative paths, origin, selected payloads, fixed values, and tool state progression. The upstream
source references for semantic attribution remain `docs/reference/event-contract.md`,
`docs/requirements/gateway-requirements.md` (REQ-E2-r and REQ-C6b), and
`docs/reference/qa-log.md` (UIM-14, UIM-72 through UIM-74, UIM-77).
