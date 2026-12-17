from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import TypedDict

REPO_ROOT = Path(__file__).resolve().parents[3]
BRANDS_DIR = REPO_ROOT / "demo-build" / "brands"


class ExpectedBrandSpec(TypedDict):
    customer_name: str
    account_id: str
    tools: list[str]
    workflows: list[str]


EXPECTED_BRANDS: dict[str, ExpectedBrandSpec] = {
    "cymbal-bank": {
        "customer_name": "Jordan Lee",
        "account_id": "ACCT-88412",
        "tools": [
            "lookup_customer_profile",
            "lookup_transactions",
            "file_transaction_dispute",
            "issue_provisional_credit",
            "reissue_card",
            "waive_fee",
        ],
        "workflows": [
            "cymbal-bank-dispute-transaction",
            "cymbal-bank-card-replacement",
            "cymbal-bank-fee-waiver",
        ],
    },
    "cymbal-mobile": {
        "customer_name": "Alex Morgan",
        "account_id": "MOB-44910",
        "tools": [
            "lookup_subscriber",
            "check_network_outage",
            "apply_bill_credit",
            "provision_international_pass",
            "troubleshoot_esim",
            "upgrade_plan",
        ],
        "workflows": [
            "cymbal-mobile-billing-dispute",
            "cymbal-mobile-roaming-pass",
            "cymbal-mobile-esim-activation",
        ],
    },
    "cymbal-direct": {
        "customer_name": "Sam Rivera",
        "account_id": "DIR-77204",
        "tools": [
            "lookup_order_status",
            "check_carrier_tracking",
            "issue_replacement_order",
            "process_instant_refund",
            "apply_loyalty_credit",
        ],
        "workflows": [
            "cymbal-direct-damaged-item-replacement",
            "cymbal-direct-late-delivery-refund",
            "cymbal-direct-return-exchange",
        ],
    },
}

REQUIRED_STEP_TYPES = {
    "INFORMATION_COLLECTION",
    "SYSTEM_ACTION",
    "INFORMATIONAL_MESSAGE",
    "MANUAL_ACTION",
    "END_WORKFLOW",
}

REQUIRED_ESCALATION_PARAMS = {
    "account_id",
    "customer_name",
    "verified",
    "urgency",
    "intent",
    "handoff_summary",
}

PROHIBITED_SIMULATION_RE = re.compile(
    r"\b(simulated|synthetic|mock|fake|demo data)\b",
    re.IGNORECASE,
)


def test_all_three_cymbal_brand_directories_and_metadata_exist() -> None:
    assert BRANDS_DIR.is_dir(), f"Missing brands directory: {BRANDS_DIR}"
    discovered = sorted(p.name for p in BRANDS_DIR.iterdir() if p.is_dir())
    assert discovered == sorted(EXPECTED_BRANDS.keys())

    for brand_id, expected in EXPECTED_BRANDS.items():
        brand_dir = BRANDS_DIR / brand_id
        brand_json_path = brand_dir / "brand.json"
        assert brand_json_path.is_file()
        data = json.loads(brand_json_path.read_text(encoding="utf-8"))

        assert data["brand_id"] == brand_id
        assert data["default_language"] == "en-US"
        assert data["publish_workflow_payload"] == {"markLive": True}

        companion_cfg = data["companion_agent_config"]
        assert companion_cfg["skillTriggeringEvent"] == "END_OF_UTTERANCE"
        skill_configs = companion_cfg.get("skillConfigs", [])
        assert skill_configs, f"{brand_id} missing skillConfigs"
        for sc in skill_configs:
            assert sc["skillTriggeringEvent"] == "END_OF_UTTERANCE"

        assert data["tools"] == expected["tools"]
        assert data["workflows"] == expected["workflows"]


def test_cymbal_inline_python_tools_ast_and_deterministic_execution() -> None:
    total_tools = 0
    for brand_id, expected in EXPECTED_BRANDS.items():
        tools_path = BRANDS_DIR / brand_id / "tools.py"
        assert tools_path.is_file()
        source = tools_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(tools_path))

        imports = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
        ]
        assert not imports, f"{brand_id}/tools.py must have zero imports for CXAS inline execution"

        func_nodes = [
            node for node in tree.body if isinstance(node, ast.FunctionDef)
        ]
        func_names = [node.name for node in func_nodes]
        assert func_names == expected["tools"]

        for node in func_nodes:
            total_tools += 1
            docstring = ast.get_docstring(node) or ""
            assert docstring.strip(), f"{brand_id}:{node.name} missing docstring"
            assert "Args:" in docstring, f"{brand_id}:{node.name} docstring missing Args section"
            assert node.returns is not None, f"{brand_id}:{node.name} missing return annotation"
            assert ast.unparse(node.returns) == "dict"

            assert node.args.args, f"{brand_id}:{node.name} must declare typed parameters"
            assert len(node.args.defaults) == len(node.args.args), (
                f"{brand_id}:{node.name} parameters must have deterministic default values"
            )
            for arg in node.args.args:
                assert arg.annotation is not None, (
                    f"{brand_id}:{node.name} parameter {arg.arg} missing type annotation"
                )

            segment = ast.get_source_segment(source, node)
            assert segment is not None
            isolated_ns: dict[str, object] = {}
            exec(compile(segment, filename=f"<{brand_id}:{node.name}>", mode="exec"), isolated_ns)
            fn = isolated_ns[node.name]
            assert callable(fn)
            first_result = fn()
            second_result = fn()
            assert isinstance(first_result, dict) and first_result
            assert first_result == second_result

    assert total_tools == 17


def test_cymbal_workflows_satisfy_private_ga_schema_and_step_types() -> None:
    total_workflows = 0
    for brand_id, expected in EXPECTED_BRANDS.items():
        wf_dir = BRANDS_DIR / brand_id / "workflows"
        assert wf_dir.is_dir()
        expected_workflows = list(expected["workflows"])
        expected_tools = set(expected["tools"])
        referenced_tools: set[str] = set()

        actual_files = sorted(p.stem for p in wf_dir.glob("*.json"))
        assert actual_files == sorted(expected_workflows)

        for wf_slug in expected_workflows:
            total_workflows += 1
            wf_path = wf_dir / f"{wf_slug}.json"
            wf = json.loads(wf_path.read_text(encoding="utf-8"))

            assert isinstance(wf.get("displayName"), str) and wf["displayName"].strip()
            assert wf.get("skillTriggeringEvent") == "END_OF_UTTERANCE"
            assert wf.get("publishConfig") == {"markLive": True}

            trigger = wf.get("workflowTriggerConfig")
            assert isinstance(trigger, dict), f"{wf_slug} missing workflowTriggerConfig"
            assert isinstance(trigger.get("triggerInstruction"), str) and trigger["triggerInstruction"].strip()
            queries = trigger.get("exampleQueries")
            assert isinstance(queries, list) and len(queries) >= 2
            assert all(isinstance(q, str) and q.strip() for q in queries)

            steps = wf.get("steps")
            assert isinstance(steps, list) and len(steps) >= 5
            step_types_seen: set[str] = set()
            has_verbatim_message = False

            for step in steps:
                assert isinstance(step.get("name"), str) and step["name"].strip()
                assert isinstance(step.get("instruction"), str) and step["instruction"].strip()
                step_type = step.get("stepType")
                assert step_type in REQUIRED_STEP_TYPES, f"{wf_slug} has invalid stepType {step_type!r}"
                step_types_seen.add(step_type)

                if step_type == "INFORMATION_COLLECTION":
                    exit_criteria = step.get("exitCriteria")
                    assert isinstance(exit_criteria, str) and exit_criteria.strip()
                elif step_type == "SYSTEM_ACTION":
                    sys_cfg = step.get("systemActionConfig")
                    assert isinstance(sys_cfg, dict), f"{wf_slug}:{step['name']} missing systemActionConfig"
                    ces_tool = sys_cfg.get("cesTool", "")
                    assert ces_tool.startswith(
                        f"projects/cymbal-demo/locations/us-central1/apps/{brand_id}/tools/"
                    ), f"Unexpected cesTool path in {wf_slug}: {ces_tool}"
                    tool_name = ces_tool.rsplit("/", 1)[-1]
                    assert tool_name in expected_tools, (
                        f"{wf_slug} references unknown tool {tool_name!r} not in {brand_id}/tools.py"
                    )
                    referenced_tools.add(tool_name)
                elif step_type == "INFORMATIONAL_MESSAGE":
                    msg_cfg = step.get("messageSuggestionConfig")
                    assert isinstance(msg_cfg, dict), f"{wf_slug}:{step['name']} missing messageSuggestionConfig"
                    assert isinstance(msg_cfg.get("suggestedMessage"), str) and msg_cfg["suggestedMessage"].strip()
                    if msg_cfg.get("verbatim") is True:
                        has_verbatim_message = True

            assert step_types_seen == REQUIRED_STEP_TYPES, (
                f"{wf_slug} missing step types: {REQUIRED_STEP_TYPES - step_types_seen}"
            )
            assert has_verbatim_message, f"{wf_slug} must include at least one verbatim INFORMATIONAL_MESSAGE step"

        assert referenced_tools == expected_tools, (
            f"{brand_id} workflows did not cover all tools in tools.py: "
            f"missing {expected_tools - referenced_tools}"
        )

    assert total_workflows == 9


def test_cymbal_virtual_agent_and_persona_contracts() -> None:
    for brand_id, expected in EXPECTED_BRANDS.items():
        brand_dir = BRANDS_DIR / brand_id
        va_path = brand_dir / "virtual_agent.json"
        instr_path = brand_dir / "virtual_agent_instruction.txt"
        persona_path = brand_dir / "persona.json"

        va = json.loads(va_path.read_text(encoding="utf-8"))
        root_agent = va["rootAgent"]
        assert root_agent["name"] == "Root_agent"
        assert root_agent["instructionFile"] == "virtual_agent_instruction.txt"
        assert set(root_agent["escalationParams"]) == REQUIRED_ESCALATION_PARAMS
        assert "end_session" in root_agent["tools"]

        instruction = instr_path.read_text(encoding="utf-8")
        assert "{@TOOL: end_session}" in instruction
        assert "session_escalated=true" in instruction
        for param in REQUIRED_ESCALATION_PARAMS:
            assert param in instruction, f"{brand_id} instruction missing escalation param {param}"

        persona = json.loads(persona_path.read_text(encoding="utf-8"))
        assert persona["customer_name"] == expected["customer_name"]
        assert persona["account_id"] == expected["account_id"]
        assert isinstance(persona.get("opening_line"), str) and persona["opening_line"].strip()
        assert isinstance(persona.get("goal"), str) and persona["goal"].strip()
        facts = persona.get("facts_to_share")
        assert isinstance(facts, list) and len(facts) >= 3
        chips = persona.get("director_chips")
        assert isinstance(chips, list) and len(chips) >= 4
        assert all(isinstance(chip, str) and chip.strip() for chip in chips)


def test_cymbal_seeds_contain_no_prohibited_simulation_words() -> None:
    for path in sorted(BRANDS_DIR.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        match = PROHIBITED_SIMULATION_RE.search(text)
        assert match is None, (
            f"Prohibited simulation term {match.group(0)!r} found in {path.relative_to(REPO_ROOT)}"
        )
