#!/usr/bin/env python3
"""走完一輪：雲端過濾、地端索引、行事曆。失敗時 exit 1。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from itsmyline.cloud.filter_service import filter_message  # noqa: E402
from itsmyline.cloud.time_extract import parse_received  # noqa: E402
from itsmyline.contract import ContractError, validate_cloud_result, validate_line_message  # noqa: E402
from itsmyline.local.sqlite_store import SqliteLocalStore  # noqa: E402

RECEIVED_AT = "2026-12-08T09:00:00+08:00"
WORK_START = "2026-12-09T15:00:00+08:00"
WORK_END = "2026-12-09T16:00:00+08:00"
WEEK_START = "2026-12-14T00:00:00+08:00"
AD_REASONS = {"ad:優惠", "ad:限時", "ad:下殺", "ad:立即選購"}
WORK_REASONS = {"important:開會", "important:報價", "important:請確認", "important:規格", "important:專案"}
LEAKS = ("專案報價", "下殺", "報價單", "立即選購", "請確認", "促銷通知")


def fail(message: str) -> None:
    print(f"FAIL {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def assert_cloud_source_has_no_storage() -> None:
    banned = ("sqlite3", "open(", ".write_text", "mkdir", "Path(")
    for path in sorted((ROOT / "src" / "itsmyline" / "cloud").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            if token in text:
                fail(f"{path.name} 含有 {token}，雲端不該碰儲存")


def snapshot() -> set[Path]:
    skip = {".git", "__pycache__"}
    found = set()
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if skip.intersection(relative.parts):
            continue
        found.add(relative)
    return found


def parser_self_check() -> None:
    received = parse_received(RECEIVED_AT)
    base = {
        "received_at": RECEIVED_AT,
        "sender_id": "U-self",
        "chat_id": "C-self",
        "chat_type": "user",
    }
    plain = filter_message({**base, "message_id": "self-plain", "text": "有一點重要"})
    if plain["classification"]["label"] != "other" or plain["calendar_events"]:
        fail(f"「有一點」不該變行事曆：{plain['classification']['label']} {plain['calendar_events']}")
    week = filter_message({**base, "message_id": "self-week", "text": "下週一開會"})
    if not week["calendar_events"] or week["calendar_events"][0]["start"] != WEEK_START:
        got = week["calendar_events"]
        fail(f"下週一應為 {WEEK_START}，實際 {got}")
    if week["calendar_events"][0]["all_day"] is not True or week["calendar_events"][0]["end"] is not None:
        fail(f"下週一應為全天：{week['calendar_events'][0]}")
    tie = filter_message({**base, "message_id": "self-tie", "text": "限時交件，請確認規格"})
    if tie["classification"]["label"] != "important" or "tie:important" not in tie["classification"]["reasons"]:
        fail(f"工作關鍵字應壓過促銷詞：{tie['classification']}")
    timed = filter_message({**base, "message_id": "self-time", "text": "明天下午 3 點開會"})
    event = timed["calendar_events"][0]
    if event["start"] != WORK_START or event["title"] != "會議":
        fail(f"明天下午 3 點應為會議 {WORK_START}，實際 {event['title']} {event['start']}")
    if received.day != 8:
        fail("基準日不是 12/8")
    print("規則自檢：有一點、下週一、明天下午 3 點、限時交件平手 通過", flush=True)


def start_server() -> tuple[subprocess.Popen[str], list[str], str, int]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    prefix = str(ROOT / "src")
    old = env.get("PYTHONPATH")
    env["PYTHONPATH"] = prefix if not old else prefix + os.pathsep + old
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "itsmyline.cloud.server", "--host", "127.0.0.1", "--port", "0"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    logs: list[str] = []

    def drain() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            logs.append(line)

    threading.Thread(target=drain, daemon=True).start()
    line = _read_stdout_line(proc, 5)
    parts = line.strip().split()
    if len(parts) != 3 or parts[0] != "LISTENING":
        fail(f"雲端沒聽 port：{line!r} stderr={''.join(logs)}")
    return proc, logs, parts[1], int(parts[2])


def _read_stdout_line(proc: subprocess.Popen[str], timeout: float) -> str:
    holder: list[str] = []

    def target() -> None:
        assert proc.stdout is not None
        holder.append(proc.stdout.readline())

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if not holder or not holder[0]:
        fail("雲端沒有在時間內開始聽 port")
    return holder[0]


def stop_server(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=2) as response:
        body = json.load(response)
    if not isinstance(body, dict):
        fail(f"回應不是 object：{url}")
    return body


def post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        body = json.load(response)
    if not isinstance(body, dict):
        fail("過濾回應不是 object")
    return body


def wait_health(proc: subprocess.Popen[str], base: str) -> dict:
    deadline = time.monotonic() + 5
    last = "no attempt"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            fail(f"雲端行程結束 code={proc.returncode}")
        try:
            return get_json(base + "/health")
        except Exception as exc:  # noqa: BLE001
            last = repr(exc)
            time.sleep(0.05)
    fail(f"健康檢查失敗：{last}")
    raise AssertionError("unreachable")


def ids(rows: list[dict]) -> list[str]:
    return [row["message_id"] for row in rows]


def main() -> None:
    assert_cloud_source_has_no_storage()
    parser_self_check()
    before = snapshot()
    fixtures = json.loads((ROOT / "demo" / "fixtures.json").read_text(encoding="utf-8"))
    messages = {item["name"]: item["input"] for item in fixtures["messages"]}
    for payload in messages.values():
        input_errors = validate_line_message(payload)
        if input_errors:
            fail("fixture 不合輸入契約：" + "; ".join(input_errors))

    proc = None
    try:
        proc, logs, host, port = start_server()
        base = f"http://{host}:{port}"
        health = wait_health(proc, base)
        if health.get("persists_user_content") is not False:
            fail(f"health 應宣告不落地：{health}")
        print(f"健康檢查：persists_user_content=false port={port}", flush=True)

        ad = post_json(base + "/v1/filter", messages["ad"])
        work = post_json(base + "/v1/filter", messages["work"])
        for name, result in (("ad", ad), ("work", work)):
            errors = validate_cloud_result(result)
            if errors:
                fail(f"{name} 不合契約：" + "; ".join(errors))

        if ad["classification"]["label"] != "ad" or ad["classification"]["index"] is not False:
            fail(f"廣告分類錯誤：{ad['classification']}")
        if ad["index_document"] is not None or ad["calendar_events"]:
            fail("廣告不該進索引或行事曆")
        if set(ad["classification"]["reasons"]) != AD_REASONS:
            fail(f"廣告原因不對：{ad['classification']['reasons']}")
        print(
            f"demo-ad：label=ad indexed=false events=0 reasons={','.join(ad['classification']['reasons'])}",
            flush=True,
        )

        if work["classification"]["label"] != "important" or work["classification"]["index"] is not True:
            fail(f"重要分類錯誤：{work['classification']}")
        if set(work["classification"]["reasons"]) != WORK_REASONS:
            fail(f"重要原因不對：{work['classification']['reasons']}")
        if work["index_document"]["tags"] != ["line", "important", "file"]:
            fail(f"索引標籤不對：{work['index_document']['tags']}")
        if work["index_document"]["title"] != "專案窗口：請確認專案報價與規格，明天下午 3 點開會。":
            fail(f"索引標題不對：{work['index_document']['title']}")
        events = work["calendar_events"]
        if len(events) != 1:
            fail(f"行事曆應為 1 筆，實際 {events}")
        event = events[0]
        if event["start"] != WORK_START or event["end"] != WORK_END or event["title"] != "會議":
            fail(f"行事曆時間不對：{event}")
        if event["all_day"] is not False or event["timezone"] != "Asia/Taipei":
            fail(f"行事曆時區不對：{event}")
        if event["source_message_id"] != "demo-work" or event["description"] != messages["work"]["text"]:
            fail("行事曆沒有指回原訊息")
        print(
            f"demo-work：label=important indexed=true events=1 start={event['start']} title={event['title']}",
            flush=True,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "local.db"
            if ROOT in db_path.resolve().parents:
                fail("示範資料庫不該在 repo 裡")
            store = SqliteLocalStore(db_path)
            try:
                try:
                    store.ingest({"schema_version": "1.0"})
                except ContractError:
                    print("地端拒絕不合契約的結果", flush=True)
                else:
                    fail("地端吃下了不合契約的結果")
                ad_ack = store.ingest(ad)
                work_ack = store.ingest(work)
                if ad_ack["indexed"] or ad_ack["calendar_event_ids"]:
                    fail(f"廣告 ack 不該索引：{ad_ack}")
                if work_ack["calendar_event_ids"] != [event["event_id"]] or work_ack["indexed"] is not True:
                    fail(f"重要 ack 不對：{work_ack}")
                ad_row = store.get_record("demo-ad")
                if ad_row is None or ad_row["label"] != "ad" or ad_row["indexed"] or ad_row["text"] != messages["ad"]["text"]:
                    fail(f"廣告標籤沒留在地端：{ad_row}")
                work_row = store.get_record("demo-work")
                if work_row is None or work_row["attachments"][0]["local_ref"] != "local://files/報價單.pdf":
                    fail(f"附件 local_ref 沒回來：{work_row}")
                if ids(store.search("報價")) != ["demo-work"]:
                    fail(f"搜尋報價：{ids(store.search('報價'))}")
                if ids(store.search("下殺")) != []:
                    fail("廣告關鍵字進了預設搜尋")
                if ids(store.search("報價單.pdf")) != ["demo-work"]:
                    fail("檔名沒進索引")
                if ids(store.search("%")) != []:
                    fail("百分號被當成萬用字元")
                if store.list_calendar_events() != work["calendar_events"]:
                    fail("地端行事曆和雲端輸出不一致：" + json.dumps(store.list_calendar_events(), ensure_ascii=False))
                store.ingest(work)
                if len(store.list_calendar_events()) != 1:
                    fail("重送後行事曆變多筆")
                if [row["message_id"] for row in store.list_records("ad")] != ["demo-ad"]:
                    fail("廣告清單不對")
                print("搜尋「報價」：1 筆 demo-work", flush=True)
                print("搜尋「下殺」：0 筆", flush=True)
                print("搜尋「報價單.pdf」：1 筆 demo-work", flush=True)
                print(f"行事曆：會議 {WORK_START} → {WORK_END}", flush=True)
                print("重送同一結果後行事曆仍為 1 筆", flush=True)
            finally:
                store.close()

        time.sleep(0.2)
        leaked = [line.strip() for line in logs if any(secret in line for secret in LEAKS)]
        if leaked:
            fail("雲端 log 含訊息內容：" + " | ".join(leaked))
        print("雲端 log 不含訊息正文", flush=True)
        created = snapshot() - before
        if created:
            fail("repo 多了檔案：" + ", ".join(str(path) for path in sorted(created)))
        print("PASS", flush=True)
    finally:
        if proc is not None:
            stop_server(proc)


if __name__ == "__main__":
    main()
