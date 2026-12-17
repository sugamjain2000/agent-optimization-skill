# Requirements registers

The [Companion source map](../README.md) connects requirements to implementation,
source research, evidence and current runs. Each row has one owning register.
Read its status and evidence there; this index does not duplicate totals.

| Register | Owns |
|---|---|
| [Consumer contract](consumer-contract.md) | What the console delivers — surface permutations, the cockpit, Companion Replay, cues — as feature/fixture tables keyed by the part, plus the consumption rules; ships inside `replay-hosts` |
| [Companion Replay](companion-replay.md) | Replay service, player, authoring and downstream acceptance; separate functional and nonfunctional EARS rows |
| [Provider contract](provider-contract.md) | Observed Google Companion API, Pub/Sub and Google UI module behavior |
| [Gateway requirements](gateway-requirements.md) | Full live Python runtime obligations |
| [Frontend requirements](frontend-requirements.md) | Shared TypeScript client and live-host obligations |
| [Cymbal Health](../../demo-build/demo-example/02-spec/requirements.md) | This live demo package’s intended Companion behavior; other live packages own their own registers |

Replay and live runtime have separate acceptance. A Replay browser proof does
not establish a provider execution. Source research establishes a contract;
exact recordings establish the captured event sequence. Shared dependencies
are linked, not counted again in Replay.

## Original register migration

The original `REQ-*` identifiers were retained when the single register was
split. A mixed requirement gained `-r` and/or `-f` siblings for separately owned
obligations. [register-history.md](register-history.md) remains the compatibility
index and historical live-demo reference. The old split narrative and counts
remain available in Git history; all source paths now use `middleware/`.

## REQ ids that were split

| Original id | Contract half | Gateway half | Frontend half |
|---|---|---|---|
| REQ-A5 | `REQ-A5` | `REQ-A5-r` | — |
| REQ-B6 | (rests on `REQ-B5`, not itself split) | `REQ-B6-r` | `REQ-B6-f` |
| REQ-C5 | `REQ-C5` | `REQ-C5-r` | `REQ-C5-f` |
| REQ-C7 | (rests on UIM-55/UIM-66) | `REQ-C7-r` | `REQ-C7-f` |
| REQ-D1 | `REQ-D1` | — | `REQ-D1-f` |
| REQ-D3 | `REQ-D3` | — | `REQ-D3-f` |
| REQ-D4 | — | `REQ-D4-r` | `REQ-D4-f` |
| REQ-D6 | `REQ-D6` | `REQ-D6-r` | — |
| REQ-E1 | `REQ-E1` | `REQ-E1-r` | — |
| REQ-E2 | `REQ-E2` | `REQ-E2-r` | `REQ-E2-f` |
| REQ-G4 | (rests on `gateway-requirements.md`) | `REQ-G4-r` | `REQ-G4-f` |
| REQ-G7 | — | `REQ-G7-r` | `REQ-G7-f` |
| REQ-J4 | — | `REQ-J4-r` | `REQ-J4-f` |
| REQ-J5 | — | `REQ-J5-r` | `REQ-J5-f` |

Every other id (64 of the 78) turned out to be wholly owned by one register
and kept its bare id there — groups F, H, and most of I are wholly the
Companion Agent's own behaviour or wholly the gateway's own obligation, with
no genuine second owner to split against.
