#!/usr/bin/env python3
"""Stdlib-only scenario validation against ``scenarios/scenario.schema.json``.

Stays dependency-free (no ``jsonschema``), validating the JSON Schema subset
used by headless/replay scenario scripts: ``type``, ``required``,
``properties``, ``additionalProperties``, ``items``, ``minItems``,
``minLength``, ``minimum``, ``pattern``, ``enum``, and ``oneOf``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).with_name("scenarios") / "scenario.schema.json"

_JSON_TYPES: dict[str, Any] = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
}


def load_schema() -> dict[str, Any]:
    with SCHEMA_PATH.open(encoding="utf-8") as handle:
        data: dict[str, Any] = json.load(handle)
        return data


def _type_ok(value: Any, json_type: str) -> bool:
    expected = _JSON_TYPES[json_type]
    if json_type in ("integer", "number") and isinstance(value, bool):
        return False
    if json_type == "integer" and isinstance(value, float):
        return value.is_integer()
    return isinstance(value, expected)


def _validate(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    json_type = schema.get("type")
    if json_type and not _type_ok(value, json_type):
        errors.append(f"{path}: expected {json_type}, got {type(value).__name__}")
        return

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than minLength {schema['minLength']}")
        pattern = schema.get("pattern")
        if pattern and not re.search(pattern, value):
            errors.append(f"{path}: {value!r} does not match pattern {pattern}")

    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and "minimum" in schema
        and value < schema["minimum"]
    ):
        errors.append(f"{path}: below minimum {schema['minimum']}")

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required '{key}'")
        properties = schema.get("properties", {})
        add_props = schema.get("additionalProperties")
        if add_props is False:
            for key in value:
                if key not in properties:
                    errors.append(f"{path}: unexpected property '{key}'")
        elif isinstance(add_props, dict):
            for key, subval in value.items():
                if key not in properties:
                    _validate(subval, add_props, f"{path}.{key}", errors)
        for key, subschema in properties.items():
            if key in value:
                _validate(value[key], subschema, f"{path}.{key}", errors)

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than minItems {schema['minItems']}")
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                _validate(item, item_schema, f"{path}[{index}]", errors)

    if "oneOf" in schema:
        branch_matches = 0
        for branch in schema["oneOf"]:
            branch_errors: list[str] = []
            _validate(value, branch, path, branch_errors)
            if not branch_errors:
                branch_matches += 1
        if branch_matches == 0:
            errors.append(f"{path}: matched none of the oneOf branches")


def validate_scenario(scenario: dict[str, Any], schema: dict[str, Any] | None = None) -> list[str]:
    """Return human-readable validation errors; empty list means valid."""
    active_schema = schema or load_schema()
    errors: list[str] = []
    _validate(scenario, active_schema, "scenario", errors)
    return errors


def is_valid(scenario: dict[str, Any], schema: dict[str, Any] | None = None) -> bool:
    return not validate_scenario(scenario, schema)
