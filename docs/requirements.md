# 需求備忘

個人版。過濾服務做成無狀態 HTTP，是為了之後能加註冊、給別人用。這一版沒有帳號，也沒有接真的 LINE webhook。

規則怎麼定、為什麼這樣切，見 [docs/decisions.md](decisions.md)。本機怎麼跑，見 [docs/run.md](run.md)。

## 產品概念

LINE 個人對話的備份與管理，方向接近 ChatLai：把已經到手上的對話留住、之後找得到。這裡多做兩件事。

- 把廣告和正在進行的工作對話或文件分開。重要的留下，而且搜尋得到。
- 時間相關的內容轉成行事曆事件。

## 核心場景

### 以 LINE 的訊息與檔案為輸入

處理單位是一則已經送到裝置上的 LINE 訊息。文字進過濾。檔案這一版只帶中繼資料：種類、檔名、mime、裝置上的 `local_ref`。檔案位元組留在裝置，請求裡沒有內容欄位；多送 `content_base64` 這類欄位會被契約拒絕。

### 分開廣告與重要工作

| 標籤 | 意義 | 預設搜尋 | 地端 |
| --- | --- | --- | --- |
| `important` | 工作對話或文件 | 進索引 | 留原文、標題、檔名 |
| `ad` | 廣告、促銷 | 不列出 | 仍留標籤與原文，方便事後對帳 |
| `other` | 兩邊關鍵字都沒中 | 不列出 | 留原文。有時間資訊可以產行事曆 |

分類用關鍵字計分，不是模型。名單與平手時怎麼判，見 `src/itsmyline/cloud/classify.py` 與決策紀錄。改名單不改下面的欄位。

### 時間相關的內容進行事曆

廣告不產事件。其他訊息若文字裡抽得到日期或時間，產一筆 `Asia/Taipei` 事件。一則訊息這一版最多一筆。抽法的限制見決策紀錄。時間只看文字，不看檔名。

## 架構

雲端做邏輯與過濾。地端做儲存與索引。

```
LINE 官方管線
    → 裝置收到
    → 本地複製（文字 + 檔案中繼資料）
    → POST /v1/filter
    → CloudFilterResult（只活在這次回應）
    → 裝置呼叫 LocalStore.ingest
    → 地端儲存與索引
```

- 訊息在傳送當下仍走 LINE 官方管線。這個工具在訊息到裝置之後才複製、才過濾。
- 雲端不永久保存用戶內容。不寫資料庫、不把正文寫進檔案、log 不印正文。請求處理完就丟。
- 雲端不呼叫地端。誰保存，由裝置上的程式決定。現在的實作是 `SqliteLocalStore`，換掉它時雲端契約不用動。
- 過濾本體是純函式 `filter_message`。HTTP 只是外殼。之後若要改成裝置本機過濾，地端仍吃同一份 `CloudFilterResult`。

## 介面契約

規範檔：

- [contracts/line_message_input.schema.json](../contracts/line_message_input.schema.json)
- [contracts/cloud_filter_result.schema.json](../contracts/cloud_filter_result.schema.json)

程式載入同一份檔做驗證。支援的 JSON Schema 子集：`type`、`const`、`enum`、`required`、`properties`、`additionalProperties: false`、`items`、`minLength`、`format: date-time`。出現不認識的關鍵字，載入時直接失敗。

`schema_version` 現在是 `"1.0"`。

### 跨欄位不變條件

這些 JSON Schema 表達不到，驗證器另外檢查。

- `label=important` 時，`index=true`，而且 `index_document.should_index=true`
- `label` 是 `ad` 或 `other` 時，`index=false`，`index_document=null`
- `label=ad` 時，`calendar_events` 是空陣列
- `calendar_events[].source_message_id` 等於 `source.message_id`
- `all_day=true` 時 `end=null`；`all_day=false` 時 `end` 是 date-time
- `timezone` 固定 `Asia/Taipei`
- `classification.reasons` 至少一個字串

### LineMessageInput

`POST /v1/filter` 的 body。

| 欄位 | 型別 | 必填 | 說明 |
| --- | --- | --- | --- |
| `message_id` | string | 是 | 裝置端訊息 id，地端主鍵 |
| `received_at` | date-time | 是 | 裝置收到的時間。相對日期以這個時間的台北日曆計算 |
| `sender_id` | string | 是 | |
| `sender_name` | string 或 null | 否 | |
| `chat_id` | string | 是 | |
| `chat_type` | `user` \| `group` \| `room` | 是 | 個人版三種同一套規則 |
| `text` | string | 是 | 可以是空字串 |
| `attachments` | array | 否 | 省略當空陣列 |
| `attachments[].kind` | `file` \| `image` \| `video` \| `audio` | 是 | |
| `attachments[].filename` | string | 是 | 參加分類，也進索引本文 |
| `attachments[].mime_type` | string 或 null | 否 | |
| `attachments[].local_ref` | string 或 null | 否 | 裝置本地位置。雲端不解讀、不抓檔 |

### CloudFilterResult

過濾的唯一輸出。

| 欄位 | 型別 | 必填 | 說明 |
| --- | --- | --- | --- |
| `schema_version` | const `"1.0"` | 是 | |
| `processed_at` | date-time | 是 | 雲端處理當下，台北時間 |
| `source.channel` | const `"line"` | 是 | |
| `source.message_id` | string | 是 | |
| `source.received_at` | date-time | 是 | 原樣回傳 |
| `source.sender_id` | string | 是 | |
| `source.sender_name` | string 或 null | 是 | 輸入沒給就是 null |
| `source.chat_id` | string | 是 | |
| `source.chat_type` | `user` \| `group` \| `room` | 是 | |
| `classification.label` | `ad` \| `important` \| `other` | 是 | |
| `classification.index` | boolean | 是 | true 才進搜尋索引 |
| `classification.reasons` | string[] | 是 | 例如 `ad:下殺`、`important:報價`、`tie:important` |
| `content.text` | string | 是 | |
| `content.attachments` | array | 是 | 四個欄位都在；輸入缺的 mime、local_ref 補 null |
| `index_document` | object 或 null | 是 | 不索引就是 null |
| `index_document.should_index` | boolean | 是 | 非 null 時必須 true |
| `index_document.title` | string | 是 | |
| `index_document.body` | string | 是 | 搜尋本文，含檔名 |
| `index_document.tags` | string[] | 是 | |
| `calendar_events` | array | 是 | 這一版最多一筆 |
| `calendar_events[].event_id` | string | 是 | `evt_` + sha256(`message_id\|start`) 的前 16 hex |
| `calendar_events[].title` | string | 是 | |
| `calendar_events[].start` | date-time | 是 | |
| `calendar_events[].end` | date-time 或 null | 是 | 有時段則為 start 加 1 小時；全天為 null |
| `calendar_events[].all_day` | boolean | 是 | |
| `calendar_events[].timezone` | const `Asia/Taipei` | 是 | |
| `calendar_events[].description` | string 或 null | 是 | 這一版放原文 |
| `calendar_events[].source_message_id` | string | 是 | |

### LocalStore

地端接收與索引的介面。`src/itsmyline/local/store.py` 是介面，`sqlite_store.py` 是現在的實作。

`ingest(result) → {message_id, label, indexed, calendar_event_ids}`

先驗證 `CloudFilterResult`。同一 `message_id` 再送一次就覆寫，該訊息舊的行事曆先刪再寫。

`search(query) → LocalRecord[]`

只查 `indexed=true`，比對 `title` 與 `body`。`query` 空字串回全部已索引紀錄。`%` 與 `_` 當字面字元。

`list_calendar_events() → CalendarEvent[]`

欄位與 `CloudFilterResult.calendar_events[]` 相同，依 `start` 排序。

`get_record(message_id) → LocalRecord 或 null`

廣告也查得到。

`list_records(label?) → LocalRecord[]`

`close()`

LocalRecord 欄位：`message_id`、`label`、`indexed`、`chat_id`、`chat_type`、`sender_id`、`sender_name`、`received_at`、`text`、`body`、`title`、`attachments`、`reasons`、`tags`、`ingested_at`。

### HTTP

| 方法 | 路徑 | 成功 |
| --- | --- | --- |
| `POST` | `/v1/filter` | 200，body 是 CloudFilterResult |
| `GET` | `/health` | 200，`{"status":"ok","persists_user_content":false,"schema_version":"1.0"}` |

錯誤 body 只有錯誤碼與欄位路徑，不回顯正文。

| 狀態 | body |
| --- | --- |
| 400 | `{"error":"invalid_json"}` 或 `{"error":"invalid_input","details":["$.text: 必填"]}` |
| 404 | `{"error":"not_found"}` |
| 413 | `{"error":"body_too_large"}`，上限 1 MiB |
| 500 | `{"error":"filter_failed"}` 或 `{"error":"contract_violation"}` |

## 這一版的範圍

做：模擬或手動匯入、關鍵字分類、可搜尋的本地 SQLite、時間訊息產出行事曆、上面的契約。

這一版不做：LINE Messaging API、登入與註冊、機器學習、檔案內文解析、一則訊息多筆行程、部署。
