# 本機執行

從 repo 根目錄：

```bash
python3 -B demo/run_demo.py
```

需要 Python 3.11+，只用標準庫。腳本會在 `127.0.0.1` 開一個臨時 port 的過濾服務，送 `demo/fixtures.json` 的兩則模擬訊息，把回應寫進暫存的 SQLite，然後檢查：

- `demo-ad`：標成廣告，不進搜尋，不進行事曆（文案裡的「今天下午 3 點」是陷阱）
- `demo-work`：標成重要，搜尋「報價」與檔名「報價單.pdf」都找得到，行事曆是 `2026-12-09T15:00:00+08:00` 的「會議」
- 雲端行程的 log 沒有訊息正文，repo 裡沒有多出資料庫檔

通過時最後一行是 `PASS`，exit code 0。失敗印 `FAIL`，exit code 1。

只開服務、不跑檢查：

```bash
PYTHONPATH=src python3 -B -m itsmyline.cloud.server --host 127.0.0.1 --port 8080
```

預設只聽 `127.0.0.1`。`POST /v1/filter` 的 body 是 `LineMessageInput`，`GET /health` 回 `persists_user_content: false`。服務本身不寫資料庫；要把結果留下，呼叫端再交給 `SqliteLocalStore.ingest`。
