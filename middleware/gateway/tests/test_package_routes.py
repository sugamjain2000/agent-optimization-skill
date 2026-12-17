"""``GET /api/v1/demo``: shape, headers, and no leaked secrets or resource ids."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from companion_gateway.config import load_config
from companion_gateway.demo_build.loader import build_root
from companion_gateway.main import create_app


def _environments_dev_example_values() -> list[str]:
    """Every leaf string value in the selected package's dev environment template.

    None of these placeholders (nor any literal ``projects/`` resource
    path) may appear in the public package descriptor — see
    ``.adlc/spec/companion-design-library.md``'s verification table.
    """

    path = build_root().parent / "05-deploy/environments" / "dev.example.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [value for value in data.values() if isinstance(value, str)]


def test_package_descriptor_shape_and_cache_header() -> None:
    with TestClient(create_app(load_config())) as client:
        response = client.get("/api/v1/demo")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=60"
    body = response.json()
    assert set(body) == {"id", "displayName", "brand", "customerCard", "examplePrompts", "callerBriefs", "persona", "golden"}

    assert body["id"] == "cymbal-health"
    assert body["displayName"] == "Cymbal Health"
    assert body["golden"] == "declined-card.json"

    assert set(body["brand"]) == {"displayName", "shortName", "disclaimer"}
    assert body["brand"]["displayName"] == "Cymbal Health"

    assert set(body["customerCard"]) == {"fields", "activity"}
    assert body["customerCard"]["fields"] == [
        {"label": "Member", "value": "Riley Okafor"},
        {"label": "Member ID", "value": "CH-40218"},
        {"label": "Plan", "value": "Choice Plus HDHP with HSA"},
        {"label": "Card", "value": "•••• 4471"},
    ]
    assert body["customerCard"]["activity"] == [
        "Rejected receipt — claim C-1042",
        "Card decline at pharmacy terminal",
        "Question about pending deposit",
    ]

    assert len(body["examplePrompts"]) == 3
    assert all(isinstance(prompt, str) and 0 < len(prompt) <= 80 for prompt in body["examplePrompts"])

    assert [character["id"] for character in body["callerBriefs"]] == ["riley", "casey"]
    riley = body["callerBriefs"][0]
    assert set(riley) == {"id", "name", "description", "scenarios"}
    assert riley["name"] == "Riley Okafor"
    assert [scenario["id"] for scenario in riley["scenarios"]] == [
        "declined-card",
        "card-status-reissue",
        "balance-and-deposits",
        "claim-documentation",
        "suspension-fraud",
    ]
    declined_card = riley["scenarios"][0]
    assert set(declined_card) == {"id", "title", "opening", "details"}
    assert declined_card["opening"] == "My card got declined at the pharmacy and I don't know why."
    assert len(declined_card["details"]) >= 2

    casey = body["callerBriefs"][1]
    assert casey["name"] == "Casey Whitfield"
    assert [scenario["id"] for scenario in casey["scenarios"]] == ["suspension-fraud"]

    assert set(body["persona"]) == {"name", "memberId", "plan"}
    assert body["persona"] == {
        "name": "Riley Okafor",
        "memberId": "CH-40218",
        "plan": "Choice Plus HDHP with HSA",
    }


def test_package_descriptor_is_public_and_gets_no_correlation_gate() -> None:
    # No X-CES-Session-Id, no OIDC token, no Origin header at all.
    with TestClient(create_app(load_config())) as client:
        response = client.get("/api/v1/demo")

    assert response.status_code == 200


def test_package_descriptor_carries_no_deployment_secrets_or_resource_ids() -> None:
    environment_values = _environments_dev_example_values()
    assert environment_values, "the dev.example.json fixture must have placeholder values to check against"

    with TestClient(create_app(load_config())) as client:
        response = client.get("/api/v1/demo")

    wire = response.text
    for value in environment_values:
        assert value not in wire, f"environment placeholder {value!r} leaked into /api/v1/demo"
    assert "projects/" not in wire
