# Cymbal Health demo design

The demo follows a health plan member contacting support about a declined
benefits card. The human agent receives member context, guidance and tools
as the conversation progresses. The supplied scenarios also cover card status,
balances and deposits, claim documentation, suspension questions and wrap-up.

## Content ownership

| Content | Source |
|---|---|
| Customer branding and cockpit card | [front-end](../03-build/front-end/README.md) |
| Caller personas and scenario openings | [callers.json](../03-build/front-end/callers.json) |
| Companion guidance | [companion-agent-v1.yaml](../03-build/live-companion/configure/versions/companion-agent-v1.yaml) |
| Member facts and tool outcomes | [members.json](../03-build/live-companion/configure/tools-app/fixtures/members.json) |
| Procedure steps | [sops.json](../03-build/live-companion/configure/tools-app/fixtures/sops.json) |
| Tool request and response contracts | [tools-app](../03-build/live-companion/configure/tools-app/README.md) |
| Guided declined-card recording | [recording](../03-build/companion-replay/recordings/declined-card.json) |
| Timed authored stories and dropdown | [Companion Replay](../03-build/companion-replay/README.md) |

## Live path

The console loads the front-end content and synthetic tool fixtures from this
build. A live Companion requires configured provider resources, tool bindings
and endpoint authentication. The version YAML governs guidance; the CES tools
app calls the shared gateway endpoints. Member lookups use exact fixture matches.
Unknown identifiers return unavailable. Confirmation-gated operations require
the configured approval flow before execution.

## Replay path

The guided view reads the recording selected by `front-end/demo.toml`.
Authored Replay stories compile their own messages, assistance and interactions;
their saved IDs identify stories in the dropdown. They display scripted tool
outcomes and do not perform live tool actions. Live and Replay share cockpit
rendering contracts while retaining separate execution paths.

Use the [expected conversation](../04-review/expected-conversation.md) to review
the declined-card capture. For the benefits consultation Replay, use its
[requirements and design](replay.md) and [presenter script](presenter.md).
