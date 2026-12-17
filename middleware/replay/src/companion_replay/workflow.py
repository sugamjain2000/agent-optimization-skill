"""Sequential authored workflow using the gateway-owned snapshot contract."""

from dataclasses import dataclass, field
from typing import Any

from companion_replay.evidence import ShapeCatalog
from companion_replay.models import ChecklistMove, WorkflowDefinition


@dataclass
class AuthoredWorkflow:
    definition: WorkflowDefinition
    active: int = -1
    finished: bool = False
    collected: dict[str, dict[str, str]] = field(default_factory=dict)

    def apply(self, move: ChecklistMove, *, workflow_id: str, catalog: ShapeCatalog) -> dict[str, Any]:
        steps = self.definition.steps
        if move.step not in {step.step_id for step in steps}:
            raise ValueError("checklist.step: unknown step")
        if self.active == -1:
            catalog.require("workflow-start")
            if move.step != steps[0].step_id:
                raise ValueError("checklist: start with the first step")
            self.active = 0
            if move.collect or move.state == "done":
                catalog.require_contract("workflow-progression")
        else:
            catalog.require_contract("workflow-progression")
        if self.finished or move.step != steps[self.active].step_id:
            raise ValueError("checklist: only the current active step can be collected or completed")
        current = steps[self.active]
        if not move.collect.keys() <= set(current.required_variables):
            raise ValueError("checklist.collect: keys must be declared required variables for this step")
        values = self.collected.setdefault(current.step_id, {})
        values.update(move.collect)
        if move.state == "done":
            if any(not values.get(key, "").strip() for key in current.required_variables):
                raise ValueError("checklist.collect: required variables must be populated before completion")
            if self.active == len(steps) - 1:
                self.finished = True
            else:
                self.active += 1
        return {
            "workflowId": workflow_id,
            "workflowDisplayName": self.definition.display_name,
            "executionState": "COMPLETED" if self.finished else "RUNNING",
            "activeStepId": steps[self.active].step_id,
            "steps": [
                {
                    "stepId": step.step_id,
                    "stepTitle": step.title,
                    "description": step.description,
                    "state": "DONE"
                    if self.finished or i < self.active
                    else "ACTIVE"
                    if i == self.active
                    else "NOT_STARTED",
                    "requiredVariables": step.required_variables,
                    "collectedVariables": dict(self.collected.get(step.step_id, {})),
                }
                for i, step in enumerate(steps)
            ],
        }
