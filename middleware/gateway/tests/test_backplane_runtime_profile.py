"""Tests for Backplane server-persisted modality presets, runtime profile, and dynamic surface meta stamping."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig
from companion_gateway.main import create_app


def test_presets_runtime_profile_optimistic_concurrency_and_dynamic_surface_metas() -> None:
    app = create_app(ConsoleConfig())
    with TestClient(app) as client:
        # 1. List the 6 canonical modality presets
        presets_res = client.get("/api/v1/backplane/presets")
        assert presets_res.status_code == 200
        presets = presets_res.json()["presets"]
        preset_ids = [p["id"] for p in presets]
        assert preset_ids == [
            "replay_showcase",
            "solo_chat_live",
            "solo_voice_dual_mic",
            "paired_co_sell",
            "customer_tenant_pilot",
            "twilio_phone_desk",
        ]

        # 2. Read initial runtime profile (version 1)
        prof_res = client.get("/api/v1/backplane/runtime-profile")
        assert prof_res.status_code == 200
        prof = prof_res.json()
        assert prof["version"] == 1
        assert prof["seating"] == "paired"

        # 3. Switch to solo_voice_dual_mic preset (version -> 2)
        put_res = client.put(
            "/api/v1/backplane/runtime-profile",
            json={
                "expected_version": 1,
                "preset_id": "solo_voice_dual_mic",
                "active_brand": "cymbal-bank",
            },
        )
        assert put_res.status_code == 200
        updated = put_res.json()
        assert updated["version"] == 2
        assert updated["preset_id"] == "solo_voice_dual_mic"
        assert updated["seating"] == "single-player"
        assert updated["transport"] == "browser"
        assert updated["composers"] == "none"
        assert updated["active_brand"] == "cymbal-bank"

        # 4. Verify dynamic /api/v1/surface/metas immediately reflects the server-persisted profile
        metas_res = client.get("/api/v1/surface/metas")
        assert metas_res.status_code == 200
        metas = metas_res.json()
        assert metas["gecx:seating"] == "single-player"
        assert metas["gecx:transport"] == "browser"
        assert metas["gecx:composers"] == "none"

        # 5. Stale expected_version returns 409 Conflict
        stale_res = client.put(
            "/api/v1/backplane/runtime-profile",
            json={"expected_version": 1, "preset_id": "solo_chat_live"},
        )
        assert stale_res.status_code == 409
        assert stale_res.json()["code"] == "STALE_RUNTIME_PROFILE"
        assert stale_res.json()["current_version"] == 2

        # 6. Switch to customer_tenant_pilot with expected_version=2 (version -> 3)
        pilot_res = client.put(
            "/api/v1/backplane/runtime-profile",
            json={"expected_version": 2, "preset_id": "customer_tenant_pilot"},
        )
        assert pilot_res.status_code == 200
        pilot = pilot_res.json()
        assert pilot["version"] == 3
        assert pilot["preset_id"] == "customer_tenant_pilot"
        assert pilot["seating"] == "paired"
        assert pilot["auth_mode"] == "invite_rbac"
        assert pilot["warm_handoff_enabled"] is True


def test_aa_demo_tenant_env_lock_prevents_downgrading_auth_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AA_DEMO_TENANT", "acme-corp")
    monkeypatch.setenv("TENANT_BOOTSTRAP_CODE", "boot-secret-123")
    monkeypatch.setenv("TENANT_ADMINS", "admin@acme-corp.example.com")

    app = create_app(ConsoleConfig())
    with TestClient(app) as client:
        # Bootstrap admin session
        boot_res = client.post(
            "/api/v1/tenant/bootstrap",
            json={"email": "admin@acme-corp.example.com", "code": "boot-secret-123"},
        )
        assert boot_res.status_code == 200

        # Active profile starts with auth_mode locked to invite_rbac
        prof = client.get("/api/v1/backplane/runtime-profile").json()
        assert prof["auth_mode"] == "invite_rbac"

        # Attempting to downgrade auth_mode to "open" fails with 409 TENANT_AUTH_MODE_LOCKED
        downgrade = client.put(
            "/api/v1/backplane/runtime-profile",
            json={"expected_version": prof["version"], "auth_mode": "open"},
        )
        assert downgrade.status_code == 409
        assert downgrade.json()["code"] == "TENANT_AUTH_MODE_LOCKED"
