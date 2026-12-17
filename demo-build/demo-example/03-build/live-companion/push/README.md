# Push the Example and Verify Cloud Configuration (`companion-sdk`)

Use the [shared `companion-sdk` workflow](../../../../03-build/live-companion/push/README.md)
(`~/Projects/tooling/companion-sdk`) for configuration linting, reconstructed prompt inspection,
push/publish, 4-point ecosystem diagnostics (`companion doctor`), and stateless CES tool testing
(`companion tools {inspect,test}`).

## Inspect & Push the Example Guidance

```sh
uv run --project ~/Projects/tooling/companion-sdk companion prompt \
  --companion-yaml demo-build/demo-example/03-build/live-companion/configure/versions/companion-agent-v1.yaml

uv run --project ~/Projects/tooling/companion-sdk companion config push \
  --file demo-build/demo-example/03-build/live-companion/configure/versions/companion-agent-v1.yaml \
  --publish
```

## Verify CES Tools & Ecosystem Wiring

Push `demo-build/demo-example/03-build/live-companion/configure/tools-app` with `cxas push`,
then run `companion doctor` and `companion tools test`:

```sh
uv run --project ~/Projects/tooling/companion-sdk companion doctor \
  --companion-yaml demo-build/demo-example/03-build/live-companion/configure/versions/companion-agent-v1.yaml \
  --profile projects/PROJECT_ID/locations/LOCATION/conversationProfiles/PROFILE_ID
```
