"""Unit tests for repo-tooling/checks/check-source-boundaries.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
BOUNDARIES_SCRIPT = REPO_ROOT / "repo-tooling" / "checks" / "check-source-boundaries.py"


def _load_boundaries() -> Any:
    spec = importlib.util.spec_from_file_location("check_source_boundaries", BOUNDARIES_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_current_repository_passes_source_boundaries() -> None:
    mod = _load_boundaries()
    errors, _warnings = mod.check_boundaries(REPO_ROOT)
    assert errors == []


def test_new_file_over_999_lines_and_portable_host_import_fail(tmp_path: Path) -> None:
    mod = _load_boundaries()
    bloated = tmp_path / "middleware" / "replay" / "src" / "bloated.py"
    bloated.parent.mkdir(parents=True, exist_ok=True)
    bloated.write_text("\n".join("x = 1" for _ in range(1000)) + "\n", encoding="utf-8")

    bad_cockpit = tmp_path / "frontend" / "src" / "cockpit" / "BadWidget.tsx"
    bad_cockpit.parent.mkdir(parents=True, exist_ok=True)
    bad_cockpit.write_text('import { foo } from "../../hosts/console/foo";\n', encoding="utf-8")

    errors, _ = mod.check_boundaries(tmp_path)
    assert any("bloated.py: 1000 lines (exceeds hard cap 999)" in e for e in errors), errors
    assert any("BadWidget.tsx:1: portable source imports from hosts/ or fixtures/" in e for e in errors), errors
