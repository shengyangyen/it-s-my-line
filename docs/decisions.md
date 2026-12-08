# 決策紀錄

2026-12-08，個人版雛形。產品需求與欄位在 [docs/requirements.md](requirements.md)。規則可以改，契約欄位這一版不跟著改。

## 執行環境

做了什麼：Python 3.11+ 標準庫。HTTP 用 `http.server`，儲存用 `sqlite3`，時區用 `zoneinfo`。沒有第三方套件。目錄是 `contracts/`、`src/itsmyline/cloud/`、`src/itsmyline/local/`、`demo/`、`docs/`。

為什麼：這一版要在乾淨環境一鍵跑完。FastAPI 要另外裝，對「先把過濾和地端接起來」沒有幫助。`filter_message` 是純函式，之後換框架只換 `server.py`。

遇到什麼：沒有。

怎麼解：不適用。

## 雲端與地端分開

做了什麼：示範用子行程起雲端，只聽 `127.0.0.1`。客戶端拿到 `CloudFilterResult` 再呼叫 `SqliteLocalStore.ingest`。`cloud/` 不 import 地端，原始碼也不准出現 `sqlite3`、`open(`、`Path(`、`mkdir`。

為什麼：需求是雲端做邏輯、地端做儲存，而且雲端不永久保存用戶內容。子行程讓兩邊不能偷偷共用一個 list。預設不聽 `0.0.0.0`，這一版沒有認證，本機以外不該摸到正文。

遇到什麼：沒有。

怎麼解：不適用。stdout 接到 pipe 時通常是區塊緩衝，所以 `LISTENING` 用 `flush=True`，子行程再加 `PYTHONUNBUFFERED=1`。這是寫的時候就放的。

## 契約

做了什麼：兩份 JSON Schema，`contract.py` 載入後驗證。支援的子集只有 `type`、`const`、`enum`、`required`、`properties`、`additionalProperties: false`、`items`、`minLength`、`format: date-time`。不認識的關鍵字在載入時失敗。schema 表達不了的跨欄位條件（廣告不准帶行事曆、important 必須索引）在 `_consistency`。

為什麼：欄位要先定，分類器與資料庫才換得掉。不引入 `jsonschema` 套件。若驗證器靜默忽略未知關鍵字，schema 會假裝有約束、程式卻沒檢查。

遇到什麼：沒有。

怎麼解：不適用。

## 分類

做了什麼：關鍵字子字串計分，名單在 `src/itsmyline/cloud/classify.py`。只有廣告詞是 `ad` 且不索引。只有工作詞是 `important` 且索引。兩邊都有時，工作詞的個數不少於廣告詞就留 `important`，並在 `reasons` 加 `tie:important` 或 `tie:ad`。都沒有是 `other`，不索引。檔名併進分類文字。廣告原文仍寫進地端，預設搜尋不列出。

為什麼：個人版要先分得出來，不需要模型。平手偏工作，避免「限時交件，請確認規格」被促銷詞吃掉。廣告仍落地端，是因為這是備份工具，標掉的意思是標籤加預設搜尋排除，不是把原文刪掉。

遇到什麼：沒有。

怎麼解：不適用。

## 時間

做了什麼：只看文字，一則最多一筆，時區 `Asia/Taipei`。認得 ISO 日期、`年月日`、`月日`、今天到大後天、週／星期／禮拜。時間認得 `下午 3 點`、`15:00`、中文數字鐘點。有上午下午或冒號才算明確時間；單獨的「一點」又沒有開會、截止這類詞，不當時間，避開「有一點重要」。沒寫結束就加一小時。只有日期就是全天。只有時間且那個鐘點已過，推到下一天。有寫日期就不往後推。`event_id` 是 `evt_` 加 `sha256(message_id|start)` 前 16 hex。廣告即使文案裡有時間也不產事件。

為什麼：LINE 上常見的寫法要能進行事曆，但促銷文的「今天下午 3 點前」不該進行事曆。`event_id` 跟訊息與開始時間綁死，同一則重送不會多一筆。

遇到什麼：沒有。

怎麼解：不適用。已知做不到的：不解析時間區間、不解析「三點前」要提前多久、不解析農曆、沒寫上午下午的「3點」當 03:00。

## 地端儲存

做了什麼：介面在 `local/store.py`，SQLite 實作在 `sqlite_store.py`。`records` 存分類與原文，`calendar_events` 存行程。`search` 只查 `indexed=1`，用 `LIKE`，`%` 與 `_` 以 `|` 跳脫。同一 `message_id` 用 UPSERT，行程先刪再寫。不合契約的結果直接拒絕。

為什麼：SQLite 3.45 有 FTS5，但預設 tokenizer 會把一整段中文當成一個 token，子字串搜尋不可靠。trigram 做得到，個人訊息量用 `LIKE` 就夠，也少一張要同步的虛擬表。之後要換 FTS 或別的資料庫，雲端輸出不用改。

遇到什麼：沒有。

怎麼解：不適用。

## 示範

做了什麼：`python3 -B demo/run_demo.py`。子行程收兩則模擬訊息，地端用暫存 SQLite。檢查廣告標籤、重要內容搜尋、檔名搜尋、行事曆時間、重送不重複、雲端 log 無正文、repo 沒有多出資料庫。

為什麼：完成標準是整條路徑真的跑過，不是只呼叫純函式。

遇到什麼：第一次就 PASS，過濾與儲存沒有回頭改。第一次的 port 是 42315。之後只補了兩件不影響結果的東西：平手規則（「限時交件，請確認規格」）的自檢，以及 `start_server` 的回傳型別註記。

怎麼解：補完再跑一次，仍 PASS。第二次 port 是 41315，輸出如下。

```
規則自檢：有一點、下週一、明天下午 3 點、限時交件平手 通過
健康檢查：persists_user_content=false port=41315
demo-ad：label=ad indexed=false events=0 reasons=ad:優惠,ad:限時,ad:下殺,ad:立即選購
demo-work：label=important indexed=true events=1 start=2026-12-09T15:00:00+08:00 title=會議
地端拒絕不合契約的結果
搜尋「報價」：1 筆 demo-work
搜尋「下殺」：0 筆
搜尋「報價單.pdf」：1 筆 demo-work
行事曆：會議 2026-12-09T15:00:00+08:00 → 2026-12-09T16:00:00+08:00
重送同一結果後行事曆仍為 1 筆
雲端 log 不含訊息正文
PASS
```
