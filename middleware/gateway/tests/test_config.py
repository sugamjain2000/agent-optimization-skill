from pathlib import Path

import pytest
from pydantic import ValidationError

from companion_gateway.config import (
    ConsoleConfig,
    PresenterRuntimeConfig,
    StorageConfig,
    SurfaceConfig,
    load_config,
)


def test_repository_configuration_is_valid_placeholders() -> None:
    config = load_config()
    assert config.provider.configured is False
    assert config.provider.location == "us"
    assert config.features.text is True
    assert config.server.allowed_origin.startswith("http://127.0.0.1")
    assert config.storage == StorageConfig(
        mode="memory",
        namespace="demo-console",
        firestore_project="",
        firestore_database="(default)",
    )
    assert config.presenter == PresenterRuntimeConfig(enabled=False)
    assert config.surface == SurfaceConfig(
        composers="both",
        transport="browser",
        seating="paired",
    )


def test_surface_composition_is_a_closed_registry() -> None:
    configured = ConsoleConfig.model_validate(
        {
            "surface": {
                "composers": "agent-only",
                "transport": "chooser",
                "seating": "single-player",
            }
        }
    )
    assert configured.surface == SurfaceConfig(
        composers="agent-only",
        transport="chooser",
        seating="single-player",
    )

    for field, bad in (
        ("composers", "customer-only"),
        ("transport", "carrier-pigeon"),
        ("seating", "crowded"),
    ):
        with pytest.raises(ValidationError):
            ConsoleConfig.model_validate({"surface": {field: bad}})
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"surface": {"surprise": True}})


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "console.config.toml"
    bad.write_text('[provider]\nproject = ""\nsurprise = true\n')
    with pytest.raises(ValidationError):
        load_config(bad)


def test_tool_review_policy_is_explicit_and_bounded(tmp_path: Path) -> None:
    assert ConsoleConfig().provider.reviewable_tool_parameters == {}
    path = tmp_path / "console.config.toml"
    path.write_text('[provider.reviewable_tool_parameters]\ncreate_case = ["subject"]\n')
    assert load_config(path).provider.reviewable_tool_parameters == {"create_case": ("subject",)}
    for policy in (
        {"bad-action": ["subject"]},
        {"create_case": ["member.id"]},
        {"create_case": ["subject", "subject"]},
    ):
        with pytest.raises(ValidationError):
            ConsoleConfig.model_validate({"provider": {"reviewable_tool_parameters": policy}})


def test_limit_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"limits": {"max_turn_chars": 0}})
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"limits": {"max_turn_chars": 4001}})
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"limits": {"max_call_seconds": 10}})
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"limits": {"max_pending_media_handshakes": 0}})

    configured = ConsoleConfig.model_validate({"limits": {"max_pending_media_handshakes": 7}})
    assert configured.limits.max_pending_media_handshakes == 7

    assert configured.limits.new_sessions_per_ten_minutes == 20
    assert configured.limits.new_sessions_burst_per_minute == 12
    assert configured.limits.lifecycle_per_minute == 12
    assert configured.limits.messages_per_minute == 60
    assert configured.limits.messages_burst_per_ten_seconds == 10
    assert configured.limits.companion_per_minute == 12
    assert configured.limits.feedback_per_minute == 10

    for field, above_maximum in {
        "new_sessions_per_ten_minutes": 21,
        "new_sessions_burst_per_minute": 13,
        "lifecycle_per_minute": 13,
        "messages_per_minute": 61,
        "messages_burst_per_ten_seconds": 11,
        "companion_per_minute": 13,
        "feedback_per_minute": 11,
    }.items():
        with pytest.raises(ValidationError):
            ConsoleConfig.model_validate({"limits": {field: above_maximum}})


def test_presenter_configuration_is_an_explicit_strict_feature_gate() -> None:
    configured = ConsoleConfig.model_validate({"presenter": {"enabled": True}})
    assert configured.presenter == PresenterRuntimeConfig(enabled=True)

    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"presenter": {"enabled": True, "cookie_mode": "hosted"}})


def test_presenter_local_admission_is_loopback_only() -> None:
    local = {"paired": {"enabled": True}, "presenter": {"enabled": True, "local_admission": True}}
    assert ConsoleConfig.model_validate(local).presenter.local_admission is True
    with pytest.raises(ValidationError, match="loopback allowed origin"):
        ConsoleConfig.model_validate({**local, "server": {"allowed_origin": "https://console.example.com"}})
    with pytest.raises(ValidationError, match="requires the presenter runtime"):
        ConsoleConfig.model_validate({"presenter": {"local_admission": True}})


@pytest.mark.parametrize(
    "storage",
    [
        {"mode": "memory", "firestore_project": "neutral-project"},
        {"mode": "memory", "firestore_database": "neutral-db"},
        {"mode": "firestore"},
        {"mode": "firestore", "firestore_project": ""},
    ],
)
def test_storage_mode_is_the_only_switch_and_requires_coherent_fields(
    storage: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"storage": storage})


def test_firestore_is_an_explicit_opt_in_with_a_safe_project() -> None:
    configured = ConsoleConfig.model_validate(
        {
            "storage": {
                "mode": "firestore",
                "firestore_project": "neutral-project",
            }
        }
    )

    assert configured.storage == StorageConfig(
        mode="firestore",
        namespace="demo-console",
        firestore_project="neutral-project",
        firestore_database="(default)",
    )


def test_checked_in_firestore_example_is_a_valid_explicit_opt_in() -> None:
    example = Path(__file__).resolve().parents[3] / "configs" / "firestore.example.toml"

    configured = load_config(example)

    assert configured.storage.mode == "firestore"
    assert configured.storage.firestore_project == "replace-with-safe-project-id"


def test_checked_in_leave_behind_example_enables_paired_hosted_memory() -> None:
    example = Path(__file__).resolve().parents[3] / "configs" / "leave-behind.example.toml"

    configured = load_config(example)

    assert configured.paired.enabled is True
    assert configured.paired.cookie_mode == "hosted"
    assert configured.server.allowed_origin == "https://replace-with-service.example"
    assert configured.storage.mode == "memory"
    assert configured.storage.firestore_project == ""
    assert configured.presenter.enabled is False


@pytest.mark.parametrize(
    "storage",
    [
        {"mode": "disk"},
        {"namespace": "unsafe/path"},
        {"namespace": "a" * 65},
        {"firestore_project": "UPPERCASE_PROJECT"},
        {"firestore_database": "unsafe/database"},
        {"surprise": True},
    ],
)
def test_storage_configuration_rejects_unknown_or_unsafe_values(
    storage: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        ConsoleConfig.model_validate({"storage": storage})
