"""Export the OpenAPI document that generates the browser's TypeScript types.

Usage: uv run python -m companion_gateway.tools.export_openapi --output ../frontend/openapi.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, cast

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ServerConfig,
    StorageConfig,
)
from companion_gateway.main import create_app
from companion_gateway.presenter.service import DenyPresenterAdmission
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderError
from companion_gateway.runtime.composition import RuntimeSecrets

_CONTRACT_PROJECT = "gecx-contract-project"
_CONTRACT_LOCATION = "us-central1"
_CONTRACT_PROFILE = "contract-profile"


@dataclass(frozen=True, slots=True)
class _ContractOnlyProvider:
    """Expose provider-backed route schemas without owning a transport.

    This object exists only long enough to ask FastAPI for its OpenAPI document.
    It cannot authenticate, allocate a network client, or dispatch an operation.
    """

    conversation_profile_name: str

    def __getattr__(self, _name: str) -> NoReturn:
        raise ProviderError(503, "OPENAPI_EXPORT_PROVIDER_DISABLED")

    async def aclose(self) -> None:
        return


def _contract_document() -> dict[str, Any]:
    """Compose the complete browser text contract from fixed inert inputs."""

    config = ConsoleConfig(
        provider=ProviderConfig(
            project=_CONTRACT_PROJECT,
            location=_CONTRACT_LOCATION,
            conversation_profile_id=_CONTRACT_PROFILE,
        ),
        features=FeatureConfig(text=True, voice=False),
        server=ServerConfig(allowed_origin="http://127.0.0.1:5173"),
        storage=StorageConfig(mode="memory", namespace="openapi-contract"),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="contract-tenant",
            room_slug="contract-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        presenter=PresenterRuntimeConfig(enabled=True),
    )
    provider = _ContractOnlyProvider(
        conversation_profile_name=(
            f"projects/{_CONTRACT_PROJECT}/locations/{_CONTRACT_LOCATION}/"
            f"conversationProfiles/{_CONTRACT_PROFILE}"
        )
    )
    app = create_app(
        config,
        runtime_secrets=RuntimeSecrets(
            session_signing_key=b"openapi-contract-only-not-a-runtime-secret",
        ),
        provider_client=cast(DialogflowClient, provider),
        presenter_admission=DenyPresenterAdmission(),
    )
    return app.openapi()


def export(output: Path) -> None:
    document = _contract_document()
    output.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    export(parser.parse_args().output)


if __name__ == "__main__":
    main()
