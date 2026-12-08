"""讀 contracts/*.schema.json 並驗證。未知的 JSON Schema 關鍵字直接拒絕。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "contracts"
SCHEMA_VERSION = "1.0"

_SUPPORTED = {
    "$schema",
    "$id",
    "title",
    "description",
    "type",
    "const",
    "enum",
    "required",
    "properties",
    "additionalProperties",
    "items",
    "minLength",
    "format",
}
_TYPES = {"object", "array", "string", "boolean", "integer", "number", "null"}


class ContractError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def _check_schema(schema: Any, path: str) -> None:
    if not isinstance(schema, dict):
        raise ContractError([f"{path}: schema 必須是 object"])
    unknown = set(schema) - _SUPPORTED
    if unknown:
        raise ContractError([f"{path}: 不支援的 JSON Schema 關鍵字 {sorted(unknown)}"])
    if "additionalProperties" in schema and schema["additionalProperties"] is not False:
        raise ContractError([f"{path}: additionalProperties 只支援 false"])
    if "format" in schema and schema["format"] != "date-time":
        raise ContractError([f"{path}: 不支援的 format"])
    if "type" in schema:
        raw = schema["type"]
        types = raw if isinstance(raw, list) else [raw]
        if not types or any(item not in _TYPES for item in types):
            raise ContractError([f"{path}: 不支援的 type {raw!r}"])
    props = schema.get("properties")
    if props is not None:
        if not isinstance(props, dict):
            raise ContractError([f"{path}.properties: 必須是 object"])
        for key, sub in props.items():
            _check_schema(sub, f"{path}.{key}")
    if "required" in schema:
        required = schema["required"]
        if not isinstance(required, list) or not all(isinstance(item, str) for item in required):
            raise ContractError([f"{path}.required: 必須是字串陣列"])
        if isinstance(props, dict):
            missing = [key for key in required if key not in props]
            if missing:
                raise ContractError([f"{path}: required 不在 properties {missing}"])
    if "items" in schema:
        _check_schema(schema["items"], path + "[]")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise ContractError([f"{path}.enum: 必須是陣列"])
    if "minLength" in schema and not isinstance(schema["minLength"], int):
        raise ContractError([f"{path}.minLength: 必須是整數"])


def _load(name: str) -> dict[str, Any]:
    path = SCHEMA_DIR / name
    with path.open(encoding="utf-8") as handle:
        schema = json.load(handle)
    _check_schema(schema, name)
    return schema


LINE_MESSAGE_SCHEMA = _load("line_message_input.schema.json")
CLOUD_RESULT_SCHEMA = _load("cloud_filter_result.schema.json")


def validate(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errors: list[str] = []
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: 必須是 {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: 不在允許值內")
    actual = _json_type(instance)
    if "type" in schema:
        expected = schema["type"]
        allowed = expected if isinstance(expected, list) else [expected]
        if actual not in allowed:
            errors.append(f"{path}: 型別應為 {'|'.join(allowed)}，實際是 {actual}")
            return errors
    if errors:
        return errors
    if actual == "null":
        return errors
    if actual == "string":
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(instance) < min_length:
            errors.append(f"{path}: 長度至少 {min_length}")
        if schema.get("format") == "date-time":
            try:
                datetime.fromisoformat(instance.replace("Z", "+00:00"))
            except ValueError:
                errors.append(f"{path}: 不是合法的 date-time")
    if actual == "object":
        props: dict[str, Any] = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}.{key}: 必填")
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in props:
                    errors.append(f"{path}.{key}: 不在契約內")
        for key, sub in props.items():
            if key in instance:
                errors.extend(validate(instance[key], sub, f"{path}.{key}"))
    if actual == "array" and "items" in schema:
        for index, item in enumerate(instance):
            errors.extend(validate(item, schema["items"], f"{path}[{index}]"))
    return errors


def validate_line_message(payload: Any) -> list[str]:
    return validate(payload, LINE_MESSAGE_SCHEMA)


def _consistency(result: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    label = result["classification"]["label"]
    indexed = result["classification"]["index"]
    document = result["index_document"]
    events = result["calendar_events"]
    if not result["classification"]["reasons"]:
        errors.append("$.classification.reasons: 至少一個")
    if label == "important":
        if indexed is not True:
            errors.append("$.classification.index: important 必須索引")
        if not isinstance(document, dict) or document.get("should_index") is not True:
            errors.append("$.index_document: important 必須帶 should_index=true")
    else:
        if indexed is not False:
            errors.append("$.classification.index: 只有 important 進索引")
        if document is not None:
            errors.append("$.index_document: 不索引時必須是 null")
    if label == "ad" and events:
        errors.append("$.calendar_events: 廣告不產行事曆")
    message_id = result["source"]["message_id"]
    for index, event in enumerate(events):
        if event["source_message_id"] != message_id:
            errors.append(f"$.calendar_events[{index}].source_message_id: 必須等於訊息 id")
        if event["all_day"]:
            if event["end"] is not None:
                errors.append(f"$.calendar_events[{index}].end: 全天必須是 null")
        elif not isinstance(event["end"], str):
            errors.append(f"$.calendar_events[{index}].end: 有時段必須有結束時間")
    return errors


def validate_cloud_result(result: Any) -> list[str]:
    errors = validate(result, CLOUD_RESULT_SCHEMA)
    if errors:
        return errors
    return _consistency(result)
