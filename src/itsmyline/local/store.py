"""地端儲存介面。換實作時保持這些方法與回傳欄位。"""

from typing import Any, Mapping, Protocol


class LocalStore(Protocol):
    def ingest(self, result: Mapping[str, Any]) -> dict[str, Any]:
        """驗證 CloudFilterResult 後寫入。同一 message_id 覆寫。"""

    def search(self, query: str) -> list[dict[str, Any]]:
        """只搜 indexed 紀錄的 title 與 body。"""

    def list_calendar_events(self) -> list[dict[str, Any]]:
        """依 start 回傳行事曆事件。"""

    def get_record(self, message_id: str) -> dict[str, Any] | None:
        """含廣告標籤。沒有則 None。"""

    def list_records(self, label: str | None = None) -> list[dict[str, Any]]:
        """依標籤列出。label 省略則全部。"""

    def close(self) -> None:
        """關掉連線。"""
