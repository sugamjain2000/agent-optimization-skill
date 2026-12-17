# Headless Companion runner

This runner proves that the leave-behind BFF can seat one Caller and one Agent,
complete a text conversation, submit a reactive Companion inquiry, and deliver
the scenario's required Agent-visible Companion events without loading the
React frontend.

It is a firing smoke, not a guidance-quality judge. The report includes only
event categories and UI-safe card/message/tool/workflow fields. It never saves
cookies, provider payloads, resource names, tool arguments/results, or call
identifiers. The runner always attempts to end the call and delete both
sessions. An occupied room fails safely; the runner never evicts a tester.

## Local hermetic smoke

From the repository root:

```sh
make headless-offline
```

This starts the production BFF graph with the existing synthetic provider,
drives both API seats, injects one test-only provider event, requires both a
`proactive_guidance` and `companion_message`, repeats the run against the same
process to prove seat cleanup, and shuts the server down. It does not discover
ADC or call Google Cloud.

It runs on demand; `make check` and `make ci` do not run it.

## Local live run

Local development gets Companion events over Pub/Sub pull. It needs no public
endpoint and no tunnel. Start the gateway with a `CONSOLE_CONFIG` that enables
paired text and with the environment's pull subscriptions, then run the
scenario from a second terminal:

```sh
CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS="suggestion:projects/PROJECT/subscriptions/SUGGESTIONS,conversation:projects/PROJECT/subscriptions/LIFECYCLE" make dev
make headless
```

Stop `make dev` when you are done. Pub/Sub splits a subscription's messages
between everything that pulls from it, so a gateway left running takes events
from other runs on the same subscription.

## Hosted Companion smoke

The text runner requires a deployed runtime whose `/api/readyz` reports
`paired_text=configured` and `provider_pull=ready`. Pass the target explicitly;
no Cloud Run URL, project, profile, or tenant is checked into this repository.

```sh
uv run --project middleware/gateway python -m companion_gateway.acceptance.headless \
  --origin https://YOUR_ADMITTED_ORIGIN \
  --tenant-slug YOUR_TENANT \
  --room-slug YOUR_ROOM
```

Run one scenario at a time. The target must already admit the operator; this tool
does not provision resources or bypass access controls.

## Scenario contract

Scenario JSON is intentionally small:

- `schemaVersion`: currently `1`.
- `id`, `title`: neutral scenario identity.
- `turns`: ordered Caller/Agent text turns; an Agent turn may use `inquiry`
  instead of `text`; optional `waitMs` is non-negative.
- `requireEventTypes`: one or more supported Agent Assist surfaces such as
  `proactive_guidance`, `companion_message`, `tool_execution`, or
  `workflow_state`.

Validate without making any HTTP requests:

```sh
make headless ARGS=--validate-only
```

Use `--output demo-build/04-review/results/NAME.json` only when a durable redacted
artifact is useful. The results directory is ignored by Git.
