# 進度紀錄

## 2026/11/26 階段 0：環境建置與 CSI 輸出
- 環境：macOS（Apple Silicon），隔離安裝（`setup_isolated.sh`）：conda 環境 Python 3.11 + cmake + ninja，ESP-IDF release/v5.3，全部放在專案的 `.env/`（約 3.5 GB）
- 晶片：兩片 ESP32-S3（S3-N16R8 模組，16 MB Flash / 8 MB PSRAM）
  - A 發射端 MAC d8:85:ac:d4:e9:28（csi_send）
  - B 接收端 MAC d8:85:ac:d3:cb:c8（csi_recv）
- 序列埠：/dev/cu.usbserial-A5069RR4（UART 孔），921600 baud
- 結果：接收端持續輸出 CSI_DATA ✅
- 資料格式：陣列長度 384 = LLTF 128 個數字（幾乎全為 0/±1，無用）+ HT-LTF 256 個數字（128 個子載波，有效約 110 個）→ 改用 HT-LTF 段
- 頻道 11、HT40（secondary below），書桌 1～2 m 時 RSSI 約 -44 dBm
- 問題與解法：
  - 第一次開機出現「failed to load RF calibration data」→ 正常現象，會自動重新校正
  - 一開始 B 沒有收到資料 → A 接上電源、兩片同時運作後就正常

## 2026/11/26 階段 1：書桌測試
- 封包率：約 74～79 筆/秒，壞行 0
  - 推測原因：序列埠頻寬（每筆約 1070 B × 78 ≈ 83 KB/s，921600 baud 上限約 92 KB/s）
- 人在附近移動時，RSSI 在 -38～-60 dBm、AGC 在 23～50 之間變動
- 即時熱圖：在兩片板子中間揮手時有明顯變化 ✅
- 韌體檢查發現：CONFIG_FORCE_GAIN=0（增益沒鎖定），而且輸出前已乘上 compensate_gain（約 0.17），解析度損失大 → 收訓練資料前要修改韌體
- 待補：靜止 / 中間揮手 / 板子後面揮手三種情況的動作指數數值與截圖

## 2026/11/28 浴室可行性測試（進行中）
- 擺位：A 在淋浴區角落、B 在門邊，高度 __ cm，距離 __ m（照片：docs/bath_layout_1.jpg）
- 結果：（貼上 analyze.py 的表格）
- 判斷：Go / No-Go
