"""REQ-H2: loopback/private/placeholder endpoints are refused, named, loudly.

Two layers: the pure classifier's accept/refuse table, and the composition
boot guard that calls it on ``CONSOLE_COMPANION_TOOLS_AUDIENCE`` — refusing
only when the deployment is not the local profile. ``config.storage.mode``
is the existing signal this repo uses to distinguish local dev from a
deployed profile (``"memory"`` for local, ``"firestore"`` for a real
deployment) — see ``companion_gateway.runtime.composition``'s own use of that field
for the identical local/deployed split elsewhere in the same function.
"""

from __future__ import annotations

import pytest

from companion_gateway.config import (
    CompanionToolsConfig,
    ConsoleConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    StorageConfig,
)
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets, compose_runtime
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.network_guard import describe_unsafe_public_endpoint

AUDIENCE = "https://gecx-aa.losoapps.com"
SERVICE_ACCOUNT_EMAIL = "service-998027031353@gcp-sa-ces.iam.gserviceaccount.com"

ACCEPT_TABLE = (
    "https://gecx-aa.losoapps.com",
    "https://my-service-abc123-uc.a.run.app",
    "https://tools.example-customer.com:8443",
)

REFUSE_TABLE = (
    ("", "empty value"),
    ("gecx-aa.losoapps.com", "scheme is not https"),
    ("http://gecx-aa.losoapps.com", "scheme is not https"),
    ("ftp://gecx-aa.losoapps.com", "scheme is not https"),
    ("https://localhost:8181", "loopback/local-network hostname"),
    ("https://printer.local", "loopback/local-network hostname"),
    ("https://127.0.0.1:8181", "loopback address"),
    ("https://[::1]:8181", "loopback address"),
    ("https://10.0.0.5", "private-network address"),
    ("https://172.16.5.5", "private-network address"),
    ("https://192.168.1.5", "private-network address"),
    ("https://REPLACE_ME.example.com", "reserved documentation domain"),
    ("https://service.example.invalid", "reserved documentation domain"),
    ("https://service.example", "reserved documentation TLD"),
)


@pytest.mark.parametrize("value", ACCEPT_TABLE)
def test_accepts_public_https_endpoints(value: str) -> None:
    assert describe_unsafe_public_endpoint(value) is None


@pytest.mark.parametrize(("value", "expected_reason_prefix"), REFUSE_TABLE)
def test_refuses_and_names_the_category(value: str, expected_reason_prefix: str) -> None:
    reason = describe_unsafe_public_endpoint(value)
    assert reason is not None
    assert reason.startswith(expected_reason_prefix)


def test_refusal_names_the_offending_host_for_a_representative_sample() -> None:
    assert "gecx-aa.losoapps.com" in describe_unsafe_public_endpoint("http://gecx-aa.losoapps.com")
    assert "10.0.0.5" in describe_unsafe_public_endpoint("https://10.0.0.5")
    assert "printer.local" in describe_unsafe_public_endpoint("https://printer.local")
    assert "::1" in describe_unsafe_public_endpoint("https://[::1]:8181")


def _config(*, storage_mode: str, firestore_project: str = "") -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        companion_tools=CompanionToolsConfig(enabled=True),
        storage=StorageConfig(
            mode=storage_mode,  # type: ignore[arg-type]
            firestore_project=firestore_project,
        ),
    )


def _secrets(audience: str) -> RuntimeSecrets:
    return RuntimeSecrets(
        session_signing_key=b"s" * 32,
        companion_tools_audience=audience,
        companion_tools_service_account_email=SERVICE_ACCOUNT_EMAIL,
    )


def test_local_profile_allows_a_loopback_companion_tools_audience() -> None:
    # The dev tunnel terminates at localhost — the local profile must keep
    # working exactly as it does today; the guard is scoped to non-local.
    runtime = compose_runtime(
        _config(storage_mode="memory"),
        secrets=_secrets("https://localhost:8181"),
    )

    assert runtime.companion_tools_ready is True


def test_non_local_profile_refuses_a_loopback_companion_tools_audience_naming_it() -> None:
    with pytest.raises(RuntimeCompositionError) as caught:
        compose_runtime(
            _config(storage_mode="firestore", firestore_project="neutral-project"),
            secrets=_secrets("https://localhost:8181"),
            document_backend=InMemoryDocumentBackend(),
        )

    message = str(caught.value)
    assert "companion tools" in message
    assert "https://localhost:8181" in message
    assert "loopback" in message


def test_non_local_profile_refuses_a_private_network_companion_tools_audience_naming_it() -> None:
    with pytest.raises(RuntimeCompositionError) as caught:
        compose_runtime(
            _config(storage_mode="firestore", firestore_project="neutral-project"),
            secrets=_secrets("https://10.0.0.5"),
            document_backend=InMemoryDocumentBackend(),
        )

    assert "https://10.0.0.5" in str(caught.value)


def test_non_local_profile_accepts_a_real_public_companion_tools_audience() -> None:
    runtime = compose_runtime(
        _config(storage_mode="firestore", firestore_project="neutral-project"),
        secrets=_secrets(AUDIENCE),
        document_backend=InMemoryDocumentBackend(),
    )

    assert runtime.companion_tools_ready is True
