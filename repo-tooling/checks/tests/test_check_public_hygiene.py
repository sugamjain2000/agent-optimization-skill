"""Unit tests for tightened public hygiene gate (frontend PII fallbacks & @google.com scan)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
HYGIENE_SCRIPT = REPO_ROOT / "repo-tooling" / "checks" / "check_public_hygiene.py"


def _load_hygiene() -> Any:
    spec = importlib.util.spec_from_file_location("check_public_hygiene", HYGIENE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_crm_panel_view_no_longer_excluded_from_google_email_or_phone_fallbacks() -> None:
    hygiene = _load_hygiene()
    assert "frontend/src/cockpit/crm/CrmPanelView.tsx" not in hygiene.EXCLUDED_EMAIL_SCAN_PATHS

    leaking_crm = """
    const PROFILE_FIELDS = [
      { label: "Name", aliases: ["name"], fallback: "Developer Name" },
      { label: "Phone", aliases: ["phone"], fallback: "7735900084" },
      { label: "Email", aliases: ["email"], fallback: "dev.user@google.com" },
    ];
    const altPhone = customer.phone ?? "+1 (415) 890-1234";
    """
    failures = hygiene.scan_text(leaking_crm, path="frontend/src/cockpit/crm/CrmPanelView.tsx")
    assert any("7735900084" in f for f in failures), failures
    assert any("@google.com" in f for f in failures), failures
    assert any("415" in f for f in failures), failures


def test_frontend_allows_em_dash_and_fictional_555_phone_fallbacks() -> None:
    hygiene = _load_hygiene()
    clean_crm = """
    const PROFILE_FIELDS = [
      { label: "Name", aliases: ["name"], fallback: "—" },
      { label: "Phone", aliases: ["phone"], fallback: "(800) 555-0199" },
      { label: "Email", aliases: ["email"], fallback: "member@cymbal.example.com" },
      { label: "ID", aliases: ["id"], fallback: "—" },
    ];
    const altPhone = customer.phone ?? "+1-415-555-0142";
    """
    failures = hygiene.scan_text(clean_crm, path="frontend/src/cockpit/crm/CrmPanelView.tsx")
    assert failures == []


def test_all_owned_dx_ops_files_pass_public_hygiene() -> None:
    hygiene = _load_hygiene()
    failures = [
        f
        for f in hygiene.scan_repository(REPO_ROOT)
        if not f.startswith("frontend/src/cockpit/crm/CrmPanelView.tsx:")
    ]
    assert failures == [], "Unexpected public hygiene violations:\n" + "\n".join(failures)
