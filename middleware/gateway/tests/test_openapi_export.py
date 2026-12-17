"""Deterministic frontend contract export for every protected text surface."""

from __future__ import annotations

import json
from pathlib import Path

from companion_gateway.tools.export_openapi import export


def _schema_ref(document: dict[str, object], path: str, method: str, *segments: str) -> str:
    current: object = document["paths"]
    for segment in (path, method, *segments):
        assert isinstance(current, dict)
        current = current[segment]
    assert isinstance(current, dict)
    reference = current.get("$ref")
    assert isinstance(reference, str)
    return reference


def test_export_is_environment_independent_and_includes_protected_text_routes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"

    monkeypatch.setenv("CONSOLE_CONFIG", str(tmp_path / "missing-one.toml"))
    monkeypatch.setenv("CONSOLE_SESSION_SIGNING_KEY", "too-short")
    export(first)

    monkeypatch.setenv("CONSOLE_CONFIG", str(tmp_path / "missing-two.toml"))
    monkeypatch.delenv("CONSOLE_SESSION_SIGNING_KEY")
    export(second)

    assert first.read_bytes() == second.read_bytes()
    document = json.loads(first.read_text())
    paths = set(document["paths"])
    assert {
        "/api/v1/sessions",
        "/api/v1/calls",
        "/api/v1/calls/{call_id}/messages",
        "/api/v1/calls/{call_id}/events",
        "/api/v1/kit/inquiry",
        "/api/v1/kit/workflow",
        "/api/demo/presenter/browser",
        "/api/demo/presenter/session",
        "/api/demo/presenter/calls",
        "/api/demo/presenter/calls/{call_id}/messages",
        "/api/demo/presenter/calls/{call_id}/events",
        "/api/demo/presenter/calls/{call_id}/events/stream",
        "/api/demo/presenter/kit/stream",
        "/api/demo/presenter/kit/inquiry",
        "/api/demo/presenter/kit/summary",
        "/api/demo/presenter/kit/feedback",
        "/api/demo/presenter/kit/gate",
        "/api/demo/presenter/kit/workflow",
    } <= paths
    assert "/api/v1/calls/{call_id}/media" not in paths
    for path, method in (
        ("/api/v1/sessions", "post"),
        ("/api/v1/session/recover", "post"),
        ("/api/v1/session/controller", "put"),
    ):
        assert (
            _schema_ref(
                document,
                path,
                method,
                "responses",
                "413",
                "content",
                "application/json",
                "schema",
            )
            == "#/components/schemas/companion_gateway__access__models__ErrorResponse"
        )


def test_exported_presenter_boundary_is_role_free_and_uses_current_schemas(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"
    export(output)
    document = json.loads(output.read_text())

    assert _schema_ref(
        document,
        "/api/demo/presenter/calls",
        "post",
        "requestBody",
        "content",
        "application/json",
        "schema",
    ) == "#/components/schemas/PresenterStartCallRequest"
    assert _schema_ref(
        document,
        "/api/demo/presenter/calls",
        "post",
        "responses",
        "201",
        "content",
        "application/json",
        "schema",
    ) == "#/components/schemas/PresenterCallResponse"
    assert _schema_ref(
        document,
        "/api/demo/presenter/calls/{call_id}/messages",
        "post",
        "requestBody",
        "content",
        "application/json",
        "schema",
    ) == "#/components/schemas/PresenterMessageRequest"
    assert _schema_ref(
        document,
        "/api/demo/presenter/calls/{call_id}/events",
        "get",
        "responses",
        "200",
        "content",
        "application/json",
        "schema",
    ) == "#/components/schemas/EventReplayResponse"

    schemas = document["components"]["schemas"]
    role_like = {"role", "authorRole", "ownerKind", "presenterSessionId"}
    for path, path_item in document["paths"].items():
        if not path.startswith("/api/demo/presenter/"):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            parameter_names = {
                parameter["name"]
                for parameter in operation.get("parameters", [])
                if isinstance(parameter, dict)
            }
            assert role_like.isdisjoint(parameter_names)

    for schema_name in (
        "PresenterControllerRequest",
        "PresenterSessionResponse",
        "PresenterStartCallRequest",
        "PresenterCallActionRequest",
        "PresenterCallResponse",
    ):
        schema = schemas[schema_name]
        assert schema["additionalProperties"] is False
        assert role_like.isdisjoint(schema["properties"])

    message_schema = schemas["PresenterMessageRequest"]
    assert message_schema["additionalProperties"] is False
    assert set(message_schema["properties"]) == {
        "authorRole",
        "idempotencyKey",
        "lastSequence",
        "messageId",
        "text",
    }
    assert message_schema["properties"]["authorRole"]["enum"] == [
        "end_user",
        "human_agent",
    ]


def test_bounded_response_is_declared_only_on_costly_operations(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"
    export(output)
    document = json.loads(output.read_text())

    bounded_operations = {
        ("/api/v1/sessions", "post"),
        ("/api/v1/agent/presence", "put"),
        ("/api/v1/calls", "post"),
        ("/api/v1/calls/{call_id}/accept", "post"),
        ("/api/v1/calls/{call_id}/decline", "post"),
        ("/api/v1/calls/{call_id}/messages", "post"),
        ("/api/v1/kit/inquiry", "post"),
        ("/api/v1/kit/summary", "post"),
        ("/api/v1/kit/feedback", "post"),
        ("/api/demo/presenter/session", "post"),
        ("/api/demo/presenter/calls", "post"),
        ("/api/demo/presenter/calls/{call_id}/messages", "post"),
        ("/api/demo/presenter/kit/inquiry", "post"),
        ("/api/demo/presenter/kit/summary", "post"),
        ("/api/demo/presenter/kit/feedback", "post"),
    }
    actual_operations = {
        (path, method)
        for path, path_item in document["paths"].items()
        for method, operation in path_item.items()
        if method in {"delete", "get", "patch", "post", "put"}
        and "429" in operation.get("responses", {})
    }

    assert actual_operations == bounded_operations
