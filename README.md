# wifi-csi-guardian — 無鏡頭長輩居家守護

用家中 WiFi 的 CSI（通道狀態資訊）偵測浴室裡的跌倒與作息異常，不需要裝鏡頭。
2026 全國 AI 專題創意競賽「資電領域組」參賽作品。

## 架構
```
ESP32-S3 A (csi_send) ──ESP-NOW 約 91Hz──> ESP32-S3 B (csi_recv_custom) ──UART 1.5Mbaud──> Mac
                                                        │
              解析 → 前處理 → 1D-CNN 推論 → 狀態機 → 跌倒警報 / 活動紀錄 → LLM 作息報告
```

## 快速開始（macOS）
```bash
bash setup_isolated.sh                 # 只需一次，全部裝在 .env/ 裡
source activate.sh                     # 每開一個新終端機都要
python tools/csi_rate.py -p /dev/cu.usbserial-XXXX
python tools/csi_live.py -p /dev/cu.usbserial-XXXX
```

## 資料夾
| 路徑 | 內容 |
|---|---|
| `tools/` | 讀取、視覺化、錄製、分析 |
| `firmware/` | ESP32 韌體（官方 esp-csi 由 setup 下載，不進 git） |
| `data/` | 原始與處理後的資料（不進 git） |
| `models/` | 訓練程式 |
| `app/` | 即時系統、通知、儀表板 |
| `docs/` | 計畫、進度紀錄、實驗結果 |

詳細的開發脈絡見 `CLAUDE.md`。
