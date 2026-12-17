# Configure a Companion version

## Start a version

The [v1 YAML](versions/companion-agent-v1.yaml) is the neutral starter. Replace
its bracketed placeholders using the approved [requirements and design](../../../02-spec).
Its single guidance entry illustrates the schema; replace it with the guidance
this demo needs. It is not a standing requirement or a finished configuration.

For a later revision, copy the chosen YAML to `versions/companion-agent-v2.yaml`
(or the next number), then update the [version index](versions/README.md).
Keep previously reviewed versions and identify the candidate explicitly.
The filename versions the demo configuration; `schemaVersion` versions its format.

## Assemble the inputs

| Folder | What to author here |
|---|---|
| [versions/](versions) | The complete guidance YAML for each named configuration revision. |
| [guidance/](guidance) | A blank guidance template for when and how assistance should appear. |
| [tools-app/](tools-app) | A minimal neutral CES starter app; extend it with this demo's tools. |
| [knowledge/](knowledge) | A blank article template and an articles folder for this demo's answers and procedures. |
| [environments/](environments) | The CES app and tool endpoint used by the push script. |

## Configuration and API boundaries

The local `companion_agent_v1` YAML supports display fields, overarching guidance
and one customer-message guidance skill. It does not represent tool bindings,
knowledge bindings or the conversation profile. Do not add invented fields:
its loader rejects unsupported fields.

The installed `aa-engineering` skill documents `companion-cli`, the existing CLI for the
Dialogflow `v2beta1` Companion resource: create, concern-specific updates,
pull and attachment to a conversation profile. That CLI uses `meta.json` and
per-concern JSON files; it does not accept this YAML directly. Prepare the
required concerns using the skill's documented format when the demo needs
those capabilities. A complete YAML-to-resource scaffold is not implemented.

The `aa-engineering` skill (`capabilities/`, `references/resource-contracts.md`)
documents knowledge dependencies and conversation-profile setup. CES tools use
the existing `cxas` workflow.
Use the [Companion source map](../../../../docs/README.md) and
[provider contract](../../../../docs/requirements/provider-contract.md) to
reconcile these resource boundaries with supported behavior. Configure only the
capabilities needed by the demo's requirements.

When the selected version and its dependencies are ready, continue to
[push and readback](../push/README.md).
