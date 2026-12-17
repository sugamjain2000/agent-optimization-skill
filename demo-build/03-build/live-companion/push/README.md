# Push, Diagnose, and Evaluate Cloud Configuration (`companion-sdk`)

Companion Agent configuration lifecycle, local immutable versioning (`versions/NNNN.yaml`),
4-point ecosystem diagnostics (`companion doctor`), reconstructed system prompt auditing
(`companion prompt`), stateless CES tool schema/execution checks (`companion tools`), and
3-Actor Goal-Window evaluations (`companion walkthrough`, `companion compare`, `companion evals`)
are managed by **`companion-sdk`** (`~/Projects/tooling/companion-sdk`, CLI verb `companion`).

Behavioral UI rehearsal through the BFF cockpit lives in [04-review](../../../04-review).

## 1. Lint & Reconstruct the Full System Prompt

Before pushing a `companion.yaml` configuration, run structural lint and inspect the
reconstructed `InstructionAgent v2` + `AI Copilot` system prompt (including token budget
and `{@TOOL: ...}` binding coverage):

```bash
uv run --project ~/Projects/tooling/companion-sdk companion lint \
  demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml

uv run --project ~/Projects/tooling/companion-sdk companion prompt \
  --companion-yaml demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml
```

## 2. Manage Local Immutable Versions & Push to GCP

Use `companion versions` for local snapshot diffs/checkouts and `companion config` to
pull, push, and publish `companionAgents` resources:

```bash
uv run --project ~/Projects/tooling/companion-sdk companion versions list \
  --file demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml

uv run --project ~/Projects/tooling/companion-sdk companion config push \
  --file demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml \
  --publish
```

## 3. Verify Ecosystem Wiring & Stateless CES Tool Execution

Push the CES tools app with `cxas push`, then verify the 4-point ecosystem graph
(`companion.yaml` $\leftrightarrow$ `CES` $\leftrightarrow$ `ConversationProfile` $\leftrightarrow$ `Pub/Sub`)
and invoke CES tools statelessly via `:retrieveToolSchema` and `:executeTool`:

```bash
uv run --project ~/Projects/tooling/companion-sdk companion doctor \
  --companion-yaml demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml \
  --profile projects/PROJECT_ID/locations/LOCATION/conversationProfiles/PROFILE_ID

uv run --project ~/Projects/tooling/companion-sdk companion tools inspect \
  --companion-yaml demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml

uv run --project ~/Projects/tooling/companion-sdk companion tools test \
  --companion-yaml demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml \
  --tool get_member_context \
  --args '{"member_id": "M-10492"}'
```
