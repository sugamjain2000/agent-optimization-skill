# 3-Actor Goal-Window Companion Evaluation Suite

Customer-neutral 3-Actor simulation definitions (`Customer` + `Human Representative` + live `Companion Agent`) for **`companion-sdk`** (`companion evals` / simulation harness).

## Layout

- `personas/customer_persona.yaml`: Fictional Cymbal Health HSA caller persona (`dana_rivera_hsa`) with phased PII disclosure rules.
- `personas/human_rep_persona.yaml`: 3-tier human contact center representative persona (`tier1_cymbal_contact_center_rep`) covering baseline greeting/verification, proactive card adherence + reactive `QueryAssistant` fallback, and staged HITL `[Run]` confirmation (`NEEDS_CONFIRMATION`).
- `simulations/simulations.yaml`: 4-act Goal-Window simulation suite exercising `proactive_guidance`, conversational `no_op` drift, `requires_citation` KB grounding, `hitl_action` tool staging (`order_new_card`, `create_follow_up_case`), and `reactive_assist` (`QueryAssistant`).

## Running Simulations

Companion publishing, immutable versioning, `doctor`, and 3-Actor evaluation runs are executed via the first-party `companion` CLI (`companion-sdk`), never ad-hoc push scripts:

```bash
companion doctor --project <PROJECT_ID> --location global
companion evals run \
  --project <PROJECT_ID> \
  --location global \
  --customer-persona evals/personas/customer_persona.yaml \
  --rep-persona evals/personas/human_rep_persona.yaml \
  --simulations evals/simulations/simulations.yaml
```
