# 事件資料契約（Event Schema v1）

> 比喻：像浴室門口的簽到簿。不是每 0.5 秒拍一張照片，而是**狀態換了才寫一行**：幾點開始、幾點結束、是什麼狀態、當時看得清不清楚。
> 所有下游（每日統計、作息報告、家屬儀表板、之後的 LINE 推播）都只讀這一種格式。

- 機器可讀版：[`event_schema.json`](event_schema.json)（JSON Schema 2020-12）
- 寫入的程式：`app/event_store.py`（SQLite `data/events.db`，不進 git）
- **一致性測試**：`tests/test_event_schema.py` 會檢查 ① SQLite 欄位和 schema 一樣（含順序）② `type`、`source`、`review_status` 的允許值和程式、SQLite `CHECK` 一樣 ③ 用 `StateTracker` 實際寫一段事件，每一列都通過 schema 驗證。改格式時，程式、schema、測試三個一起改。

## 欄位

| 欄位 | 型別 | 說明 | 例子 |
|---|---|---|---|
| `event_id` | 字串（uuid4） | 每個事件唯一 | `0b6f1f4e-9a7e-4c1b-…` |
| `device_id` | 字串 | 哪一間浴室 | `bath-01` |
| `type` | 列舉 | `empty` 無人／`active` 活動／`still` 靜止／`lying` 躺地／`fall_alert` 疑似跌倒／`unavailable` 無法判定 | `lying` |
| `start_ts` | 數字（Unix 秒，UTC） | 事件開始；去抖動後回推到第一次看到的時間 | `1797312345.2` |
| `end_ts` | 數字或 null | 進行中 = null；`fall_alert` 是瞬間事件，`end_ts = start_ts` | `1797312400.0` |
| `confidence` | 0～1 或 null | 狀態事件 = 活動模型機率平均；`fall_alert` = P(跌倒)；`unavailable` = null | `0.69` |
| `quality` | 物件或 null | 事件開始那一秒的觀察品質：`pkt_rate`、`loss`、`gap_s`、`noise_ratio`、`state`（OK／DEGRADED／UNAVAILABLE） | `{"pkt_rate": 88.0, "loss": 0.02, …, "state": "OK"}` |
| `model_version` | 字串或 null | 哪個模型判斷的 | `rf_S01+S02_to_S03+S03b`、`booth-rule`、`sim-1` |
| `notified` | 0／1 | 有沒有推播給家屬 | `1` |
| `review_status` | 列舉 | `pending` 待確認／`confirmed` 確認／`false_alarm` 誤報（家屬在儀表板按，只對 `fall_alert` 有意義） | `pending` |
| `source` | 列舉 | `live` 即時／`replay` 重播展示／`simulated` 模擬資料。**儀表板和報告一律標示來源**，展示資料不會和真實資料混在一起 | `replay` |

### 一個跌倒警報長這樣
```json
{
  "event_id": "0b6f1f4e-9a7e-4c1b-8d2a-3f4e5a6b7c8d",
  "device_id": "bath-01",
  "type": "fall_alert",
  "start_ts": 1797312345.2,
  "end_ts": 1797312345.2,
  "confidence": 0.69,
  "quality": {"pkt_rate": 88.0, "loss": 0.02, "gap_s": 0.05, "noise_ratio": 1.2, "state": "OK"},
  "model_version": "rf_S01+S02_to_S03+S03b",
  "notified": 1,
  "review_status": "pending",
  "source": "live"
}
```

## 怎麼產生事件（`StateTracker`）
- 即時系統每 1 秒交一次「活動狀態＋觀察品質」。新狀態要**連續 3 秒**才算數（去抖動），開始時間回推。
- **「無法判定」優先**：品質閘門是 UNAVAILABLE 時，不管活動模型說什麼，都記成 `unavailable`，而且立刻記（不等 3 秒）。
- `fall_alert` 由兩段式跌倒模型另外寫入，不是活動模型的「跌倒」類別（2 秒視窗分不出跌倒和快速坐下）。
- 校正中、展場模式（沒有活動模型）不記狀態事件。

## ⚠ 沒有事件不等於正常
| 情況 | 資料庫裡看到 | 正確的解讀 |
|---|---|---|
| 有人、看得清楚 | `active`／`still`／`lying` | 依事件判斷 |
| 看不清楚（掉包、中斷、太吵） | `unavailable` | **這段時間不知道發生什麼事**；每日統計算 `unavailable_minutes`，≥ 30 分鐘時報告會寫「這段時間的紀錄不完整」 |
| 系統沒開、筆電睡眠 | **什麼都沒有** | 一樣是**不知道**，不是「沒事」。一整天都沒有事件時報告寫「設備可能沒有開啟」 |
| 跌倒但模型沒抓到 | 沒有 `fall_alert` | 期末測試 12 次跌倒漏掉 5 次。**沒有警報不等於沒有跌倒；系統不取代緊急救援** |

觀察有效時段 ＝ 有事件、而且 `type` 不是 `unavailable` 的時間。目前每日統計有算「無法判定」分鐘數；**「系統沒開」的分鐘數還沒算（規劃中）**，報告只在整天沒資料時提醒。

## 和 plan.md 草案不一樣的地方（有意的決定）
| plan.md 草案 | 實作 | 為什麼 |
|---|---|---|
| `type`：presence／activity／still／lying／fall_suspected／unavailable | empty／active／still／lying／fall_alert／unavailable | 直接對應活動模型的 5 類（`dataset.CLASSES`），不用再轉一次；`fall_alert` 強調「是警報，不是診斷」 |
| 時間用 ISO 8601 字串 | Unix 秒（數字） | SQLite 依時間範圍查詢、算分鐘數比較簡單；對外匯出（報告、API）時再轉成 ISO 8601（+08:00） |
| `review_status`：unreviewed | `pending` | 儀表板按鈕的用語（待確認） |
| 沒有 `source` | 加 `source` | 展示時有即時、重播、模擬三種資料，必須分開，避免把模擬資料當成真實紀錄 |
| `model_version`：`rf-final-<commit>` | 模型檔名（`rf_S01+S02_to_S03+S03b`） | 模型檔名已經唯一對應凍結版本；commit 與檔案雜湊記在 W7 的重現性文件（規劃中） |
