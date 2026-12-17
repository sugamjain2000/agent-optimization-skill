"""Schema-validation tests for testing/replay/validate.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

RUNNER_DIR = Path(__file__).resolve().parent.parent
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

import validate


def _good_scenario() -> dict[str, Any]:
    return {
        "scenario_id": "cymbal-card-decline",
        "title": "Cymbal HSA card decline",
        "persona": {"name": "Dana", "opening": "Hi.", "goal": "Check declined swipe."},
        "member_id": "CY-40218",
        "turns": [
            {"speaker": "caller", "text": "Hi, my member ID is CY-40218."},
            {"speaker": "agent", "inquiry": "What is the member's card status?"},
        ],
        "expect": {"cards": ["Card Decline"], "tools": ["get_member_context"], "kb_docs": []},
    }


class ScenarioSchemaValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = validate.load_schema()

    def test_good_scenario_passes(self) -> None:
        self.assertTrue(validate.is_valid(_good_scenario(), self.schema))

    def test_missing_member_id_fails(self) -> None:
        scenario = _good_scenario()
        del scenario["member_id"]
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("member_id" in err for err in errors), errors)

    def test_missing_or_empty_turns_fails(self) -> None:
        scenario = _good_scenario()
        scenario["turns"] = []
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("minItems" in err for err in errors), errors)

    def test_turn_without_text_or_inquiry_fails(self) -> None:
        scenario = _good_scenario()
        scenario["turns"] = [{"speaker": "caller"}]
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("oneOf" in err for err in errors), errors)

    def test_bad_member_id_pattern_fails(self) -> None:
        scenario = _good_scenario()
        scenario["member_id"] = "40218"
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("pattern" in err for err in errors), errors)

    def test_unknown_property_fails(self) -> None:
        scenario = _good_scenario()
        scenario["unexpected"] = True
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("unexpected property" in err for err in errors), errors)

    def test_expect_workflows_validates_and_rejects_bad_state(self) -> None:
        scenario = _good_scenario()
        scenario["expect"]["workflows"] = [
            {
                "workflow_id": "wf_card_decline",
                "state": "COMPLETED",
                "step_ids": ["step-1", "step-2"],
                "step_variables": {"claim_id": "CLM-100"},
            }
        ]
        self.assertEqual(validate.validate_scenario(scenario, self.schema), [])

        scenario["expect"]["workflows"][0]["state"] = "BOGUS_STATE"
        errors = validate.validate_scenario(scenario, self.schema)
        self.assertTrue(any("BOGUS_STATE" in err for err in errors), errors)


if __name__ == "__main__":
    unittest.main()
