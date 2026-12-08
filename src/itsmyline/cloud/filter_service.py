"""純函式過濾。不做 I/O，呼叫端負責把結果交給地端。"""

from __future__ import annotations

import re
from typing import Any

from itsmyline.cloud.classify import classify
from itsmyline.cloud.time_extract import extract_event, now_iso, parse_received
from itsmyline.contract import ContractError, validate_cloud_result


def _normalize_attachments(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for item in items:
        normalized.append(
            {
                "kind": item["kind"],
                "filename": item["filename"],
                "mime_type": item["mime_type"] if "mime_type" in item else None,
                "local_ref": item["local_ref"] if "local_ref" in item else None,
            }
        )
    return normalized


def _title(text: str, sender_name: str | None) -> str:
    stripped = text.strip()
    line = stripped.splitlines()[0] if stripped else "（無內文）"
    line = re.sub(r"\s+", " ", line)[:40]
    if sender_name:
        return f"{sender_name}：{line}"
    return line


def _body(text: str, filenames: list[str]) -> str:
    parts: list[str] = []
    if text.strip():
        parts.append(text.strip())
    names = " ".join(name for name in filenames if name)
    if names:
        parts.append(names)
    return "\n".join(parts)


def filter_message(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload["text"]
    attachments = list(payload.get("attachments") or [])
    filenames = [item["filename"] for item in attachments]
    label, indexed, reasons = classify("\n".join([text, *filenames]))
    events = []
    if label != "ad":
        event = extract_event(text, parse_received(payload["received_at"]), payload["message_id"])
        if event is not None:
            events.append(event)
    sender_name = payload["sender_name"] if "sender_name" in payload else None
    index_document = None
    if indexed:
        tags = ["line", "important"]
        if filenames:
            tags.append("file")
        index_document = {
            "should_index": True,
            "title": _title(text, sender_name),
            "body": _body(text, filenames),
            "tags": tags,
        }
    result = {
        "schema_version": "1.0",
        "processed_at": now_iso(),
        "source": {
            "channel": "line",
            "message_id": payload["message_id"],
            "received_at": payload["received_at"],
            "sender_id": payload["sender_id"],
            "sender_name": sender_name,
            "chat_id": payload["chat_id"],
            "chat_type": payload["chat_type"],
        },
        "classification": {
            "label": label,
            "index": indexed,
            "reasons": reasons,
        },
        "content": {
            "text": text,
            "attachments": _normalize_attachments(attachments),
        },
        "index_document": index_document,
        "calendar_events": events,
    }
    errors = validate_cloud_result(result)
    if errors:
        raise ContractError(errors)
    return result
