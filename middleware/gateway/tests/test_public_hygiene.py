from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
HYGIENE_SCRIPT = REPO_ROOT / "repo-tooling" / "checks" / "check_public_hygiene.py"


def _load_hygiene_module() -> Any:
    spec = importlib.util.spec_from_file_location("check_public_hygiene", HYGIENE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_layer_1_structural_gcp_resource_regex_blocks_internal_and_customer_projects() -> None:
    hygiene = _load_hygiene_module()

    leaking_snippet = """
    profile = "projects/gecx-gtm-sales/locations/global/conversationProfiles/prof-1"
    app = "projects/contoso-retail-prod/locations/us-central1/apps/contoso-app"
    sandbox = "projects/google.com:nextgen-sandbox/locations/global/companionAgents/ca-1"
    """
    failures: list[str] = hygiene.scan_text(leaking_snippet, path="src/config.py")
    assert len(failures) == 3
    assert any("gecx-gtm-sales" in f and "src/config.py:2" in f for f in failures)
    assert any("contoso-retail-prod" in f and "src/config.py:3" in f for f in failures)
    assert any("google.com:nextgen-sandbox" in f and "src/config.py:4" in f for f in failures)


def test_layer_1_allows_cymbal_and_template_placeholders() -> None:
    hygiene = _load_hygiene_module()

    clean_snippet = """
    bank_tool = "projects/cymbal-demo/locations/us-central1/apps/cymbal-bank/tools/waive_fee"
    templated = "projects/{project}/locations/{loc}/apps/{app}/tools/lookup_transactions"
    angle_placeholder = "projects/<project>/locations/global/conversationProfiles/example"
    upper_placeholder = "projects/PROJECT_ID/locations/LOCATION/companionAgents/cymbal-bank"
    prefix_allowed = "projects/example-tenant/locations/global/companionAgents/agent-1"
    """
    failures: list[str] = hygiene.scan_text(
        clean_snippet, path="demo-build/brands/cymbal-bank/workflow.json"
    )
    assert failures == []


def test_layer_2_tracked_file_denylist_blocks_secrets_and_allows_examples() -> None:
    hygiene = _load_hygiene_module()

    bad_paths = [
        ".env",
        "middleware/gateway/.env.local",
        "secrets/argolis.sa.json",
        "config/client-credentials.json",
        "credentials.json",
        "configs/tenant.local.toml",
    ]
    failures: list[str] = hygiene.check_tracked_paths(bad_paths)
    assert len(failures) == len(bad_paths)

    good_paths = [
        ".env.example",
        "configs/.env.example",
        "configs/leave-behind.example.toml",
        "demo-build/brands/cymbal-bank/brand.json",
        "demo-build/brands/cymbal-bank/persona.json",
    ]
    assert hygiene.check_tracked_paths(good_paths) == []


def test_layer_3_blocks_corp_domains_internal_emails_private_keys_and_env_denylist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hygiene = _load_hygiene_module()
    monkeypatch.setenv("AA_HYGIENE_DENYLIST", "northwind-payer,veridian-bank")

    bad_runtime_code = """
    endpoint = "https://ces-console-dev.corp.google.com/v1beta"
    owner = "engineer@google.com"
    key = "-----BEGIN RSA PRIVATE KEY-----"
    customer = "Configured for northwind-payer pilot"
    """
    failures: list[str] = hygiene.scan_text(bad_runtime_code, path="src/runtime.py")
    assert any(".corp.google.com" in f for f in failures)
    assert any("@google.com" in f for f in failures)
    assert any("private key" in f for f in failures)
    assert any("northwind-payer" in f for f in failures)


def test_repository_passes_all_three_public_hygiene_layers() -> None:
    hygiene = _load_hygiene_module()
    failures: list[str] = hygiene.scan_repository(REPO_ROOT)
    assert failures == [], "Repository failed public hygiene check:\n" + "\n".join(failures)
