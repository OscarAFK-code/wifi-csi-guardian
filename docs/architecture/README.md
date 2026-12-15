# 架構文件（決賽 W5）

| 文件 | 內容 |
|---|---|
| [`c4_context.svg`](c4_context.svg) | C4 Level 1 系統情境圖：長者、家屬、展示操作者、Telegram、LINE（規劃中）、Claude API |
| [`c4_container.svg`](c4_container.svg) | C4 Level 2 容器圖：兩片 ESP32、筆電上的即時偵測／品質閘門／事件資料庫／每日統計與報告／儀表板 |
| [`build_c4.py`](build_c4.py) | 兩張圖的原始檔（`/usr/bin/python3 -E docs/architecture/build_c4.py`）。**改圖改這支，不要手改 svg** |
| [`event_schema.md`](event_schema.md)、[`event_schema.json`](event_schema.json) | 事件資料契約；`tests/test_event_schema.py` 檢查和程式實際寫入的格式一致 |
| [`interfaces.md`](interfaces.md) | 介面契約：跌倒警報 → 通知服務；每日統計 → LLM 作息報告 |
| [`adr-001-edge-vs-cloud.md`](adr-001-edge-vs-cloud.md) | 決策：跌倒判斷放本機，不上傳 CSI |
| [`adr-002-rf-vs-cnn.md`](adr-002-rf-vs-cnn.md) | 決策：隨機森林，不用 1D-CNN（期末測試 5.7 vs 90.9 次/時） |

圖例：藍底實線＝已實作；白底虛線＝規劃中；橘色「待驗收」＝程式完成、待實機驗收（驗收後改 `build_c4.py` 的 `pending=` 再重產）。
放上 A1 海報：圖寬 ≥ 46 cm 時，最小的字 ≥ 24 pt。
