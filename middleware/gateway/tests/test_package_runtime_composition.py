"""Package wiring in composition: boot refusal, unconditional mount, CompanionToolService."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from companion_gateway.companion_tools.models import CompanionToolsConfiguration
from companion_gateway.config import CompanionToolsConfig, ConsoleConfig, PairedRuntimeConfig
from companion_gateway.main import create_app
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets, compose_runtime

AUDIENCE = "gecx-aa.losoapps.com"
SERVICE_ACCOUNT_EMAIL = "service-998027031353@gcp-sa-ces.iam.gserviceaccount.com"


def test_an_unresolvable_build_fails_boot_closed(monkeypatch) -> None:
    monkeypatch.setenv("CONSOLE_BUILD_DIR", "does-not-exist")
    config = ConsoleConfig()

    with pytest.raises(RuntimeCompositionError, match="does-not-exist"):
        compose_runtime(config)


def test_the_default_selection_loads_cymbal_health_even_without_the_paired_runtime() -> None:
    runtime = compose_runtime(ConsoleConfig())

    assert runtime.package.id == "cymbal-health"
    assert runtime.package.manifest.persona.member_id == "CH-40218"


def test_the_package_route_is_mounted_regardless_of_every_other_feature_flag() -> None:
    app = create_app(ConsoleConfig())

    with TestClient(app) as client:
        response = client.get("/api/v1/demo")

    assert response.status_code == 200
    assert response.json()["id"] == "cymbal-health"


def test_companion_tool_service_reads_the_selected_packages_directory_and_catalog() -> None:
    config = ConsoleConfig(
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
    )
    runtime = compose_runtime(
        config,
        secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
    )

    # Companion tools is not enabled in this config, but the package still
    # loads unconditionally (the public descriptor route needs it either way).
    assert runtime.package.id == "cymbal-health"
    assert runtime.companion_tools_service is None

    enabled_config = config.model_copy(update={"companion_tools": CompanionToolsConfig(enabled=True)})
    enabled_runtime = compose_runtime(
        enabled_config,
        secrets=RuntimeSecrets(
            session_signing_key=b"s" * 32,
            companion_tools_audience=AUDIENCE,
            companion_tools_service_account_email=SERVICE_ACCOUNT_EMAIL,
        ),
    )
    assert enabled_runtime.companion_tools_configuration == CompanionToolsConfiguration(
        audience=AUDIENCE,
        service_account_email=SERVICE_ACCOUNT_EMAIL,
    )
    service = enabled_runtime.companion_tools_service
    assert service is not None
    assert service.directory is enabled_runtime.package.directory
