"""LocalStore 的 SQLite 實作。搜尋用 LIKE，個人訊息量用不到另外的全文索引表。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from itsmyline.contract import ContractError, validate_cloud_result

_TAIPEI = ZoneInfo("Asia/Taipei")


def _now() -> str:
    return datetime.now(_TAIPEI).isoformat(timespec="seconds")


def _like(query: str) -> str:
    escaped = query.replace("|", "||").replace("%", "|%").replace("_", "|_")
    return f"%{escaped}%"


class SqliteLocalStore:
    """實作 LocalStore。雲端行程不該 import 這個模組。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS records (
                message_id TEXT PRIMARY KEY,
                schema_version TEXT NOT NULL,
                label TEXT NOT NULL,
                indexed INTEGER NOT NULL,
                chat_id TEXT NOT NULL,
                chat_type TEXT NOT NULL,
                sender_id TEXT NOT NULL,
                sender_name TEXT,
                received_at TEXT NOT NULL,
                text TEXT NOT NULL,
                body TEXT NOT NULL,
                title TEXT,
                attachments_json TEXT NOT NULL,
                reasons_json TEXT NOT NULL,
                tags_json TEXT NOT NULL,
                ingested_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS calendar_events (
                event_id TEXT PRIMARY KEY,
                message_id TEXT NOT NULL,
                title TEXT NOT NULL,
                start TEXT NOT NULL,
                end TEXT,
                all_day INTEGER NOT NULL,
                timezone TEXT NOT NULL,
                description TEXT,
                FOREIGN KEY (message_id) REFERENCES records(message_id)
            );
            """
        )

    def close(self) -> None:
        self._conn.close()

    def ingest(self, result: Mapping[str, Any]) -> dict[str, Any]:
        errors = validate_cloud_result(result)
        if errors:
            raise ContractError(errors)
        source = result["source"]
        classification = result["classification"]
        content = result["content"]
        document = result["index_document"]
        message_id = source["message_id"]
        indexed = 1 if classification["index"] else 0
        if document:
            title = document["title"]
            body = document["body"]
            tags = document["tags"]
        else:
            title = None
            body = content["text"]
            tags = []
        with self._conn:
            self._conn.execute("DELETE FROM calendar_events WHERE message_id = ?", (message_id,))
            self._conn.execute(
                """
                INSERT INTO records (
                    message_id, schema_version, label, indexed, chat_id, chat_type,
                    sender_id, sender_name, received_at, text, body, title,
                    attachments_json, reasons_json, tags_json, ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    schema_version = excluded.schema_version,
                    label = excluded.label,
                    indexed = excluded.indexed,
                    chat_id = excluded.chat_id,
                    chat_type = excluded.chat_type,
                    sender_id = excluded.sender_id,
                    sender_name = excluded.sender_name,
                    received_at = excluded.received_at,
                    text = excluded.text,
                    body = excluded.body,
                    title = excluded.title,
                    attachments_json = excluded.attachments_json,
                    reasons_json = excluded.reasons_json,
                    tags_json = excluded.tags_json,
                    ingested_at = excluded.ingested_at
                """,
                (
                    message_id,
                    result["schema_version"],
                    classification["label"],
                    indexed,
                    source["chat_id"],
                    source["chat_type"],
                    source["sender_id"],
                    source["sender_name"],
                    source["received_at"],
                    content["text"],
                    body,
                    title,
                    json.dumps(content["attachments"], ensure_ascii=False),
                    json.dumps(classification["reasons"], ensure_ascii=False),
                    json.dumps(tags, ensure_ascii=False),
                    _now(),
                ),
            )
            for event in result["calendar_events"]:
                self._conn.execute(
                    """
                    INSERT INTO calendar_events (
                        event_id, message_id, title, start, end, all_day, timezone, description
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["event_id"],
                        event["source_message_id"],
                        event["title"],
                        event["start"],
                        event["end"],
                        1 if event["all_day"] else 0,
                        event["timezone"],
                        event["description"],
                    ),
                )
        return {
            "message_id": message_id,
            "label": classification["label"],
            "indexed": bool(indexed),
            "calendar_event_ids": [event["event_id"] for event in result["calendar_events"]],
        }

    def search(self, query: str) -> list[dict[str, Any]]:
        if query == "":
            rows = self._conn.execute(
                """
                SELECT * FROM records
                WHERE indexed = 1
                ORDER BY received_at, message_id
                """
            )
        else:
            pattern = _like(query)
            rows = self._conn.execute(
                """
                SELECT * FROM records
                WHERE indexed = 1
                  AND (
                    IFNULL(title, '') LIKE ? ESCAPE '|'
                    OR IFNULL(body, '') LIKE ? ESCAPE '|'
                  )
                ORDER BY received_at, message_id
                """,
                (pattern, pattern),
            )
        return [self._record(row) for row in rows]

    def list_calendar_events(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT event_id, message_id, title, start, end, all_day, timezone, description
            FROM calendar_events
            ORDER BY start, event_id
            """
        )
        return [
            {
                "event_id": row["event_id"],
                "title": row["title"],
                "start": row["start"],
                "end": row["end"],
                "all_day": bool(row["all_day"]),
                "timezone": row["timezone"],
                "description": row["description"],
                "source_message_id": row["message_id"],
            }
            for row in rows
        ]

    def get_record(self, message_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM records WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        if row is None:
            return None
        return self._record(row)

    def list_records(self, label: str | None = None) -> list[dict[str, Any]]:
        if label is None:
            rows = self._conn.execute(
                "SELECT * FROM records ORDER BY received_at, message_id"
            )
        else:
            rows = self._conn.execute(
                "SELECT * FROM records WHERE label = ? ORDER BY received_at, message_id",
                (label,),
            )
        return [self._record(row) for row in rows]

    def _record(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "message_id": row["message_id"],
            "label": row["label"],
            "indexed": bool(row["indexed"]),
            "chat_id": row["chat_id"],
            "chat_type": row["chat_type"],
            "sender_id": row["sender_id"],
            "sender_name": row["sender_name"],
            "received_at": row["received_at"],
            "text": row["text"],
            "body": row["body"],
            "title": row["title"],
            "attachments": json.loads(row["attachments_json"]),
            "reasons": json.loads(row["reasons_json"]),
            "tags": json.loads(row["tags_json"]),
            "ingested_at": row["ingested_at"],
        }
