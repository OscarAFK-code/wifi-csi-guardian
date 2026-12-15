# wifi-csi-guardian — 無鏡頭長輩浴室守護

[![tests](https://github.com/OscarAFK-code/wifi-csi-guardian/actions/workflows/tests.yml/badge.svg)](https://github.com/OscarAFK-code/wifi-csi-guardian/actions/workflows/tests.yml)

**用兩片 ESP32-S3 讀 WiFi 的 CSI（通道狀態資訊），不裝鏡頭、不用配戴，就能在浴室偵測跌倒並通知家人。**
2026 全國 AI 專題創意競賽「資電領域組」參賽作品（初賽通過，決賽 2026/12/19）。

- 展示影片：⏳（決賽短片上傳後補連結）
- 成績（模型凍結後才錄的期末測試，12 次跌倒）：兩段式隨機森林抓到 7 次、平常時段每小時誤報 5.7 次、F1 0.67；照平常使用浴室 44 分鐘 0 次誤報（決賽補充實驗，坐馬桶時 68% 的時間系統回報「無法判定」）。細節與限制見 [`docs/finals/pitch.md`](docs/finals/pitch.md) 第 6 節
- 重現成績：[`REPRODUCE.md`](REPRODUCE.md)

## 架構

![C4 容器圖](docs/architecture/c4_container.svg)

```
ESP32-S3 A（csi_send）──ESP-NOW 約 90 筆/秒──> ESP32-S3 B（自製 csi_recv_custom）──UART 1.5 Mbaud──> 筆電
  → 每封包正規化、內插成 100 Hz（ml/prep.py）
  → 動作指數尖峰當候選（ml/candidates.py）→ 看倒下後 7.5 秒，隨機森林判斷（models/rf_S01+S02_to_S03+S03b.joblib，門檻 0.40）
  → 觀察品質閘門（ml/quality_gate.py）：看不清楚就回報「無法判定」，不亂猜
  → 警報推播（Discord／Telegram）、事件紀錄 → 每日統計 → LLM 作息報告 → 家屬儀表板（app/）
```
架構文件、Event Schema、ADR：[`docs/architecture/`](docs/architecture/)

## 快速開始

**不用板子、不用資料**（任何電腦，Python 3.11）：
```bash
pip install -r requirements-ci.txt
python -m pytest -q tests                         # 合成 CSI 的自動測試（CI 跑的就是這個）
python app/simulate_week.py && python app/dashboard.py   # 模擬一週 → http://127.0.0.1:8765（模擬資料）
```

**開發機（macOS，有板子）**：
```bash
bash setup_isolated.sh                            # 只需一次，全部裝在 .env/（conda、ESP-IDF）
source activate.sh                                # 每開一個新終端機都要
python tools/preflight.py                         # 開機檢查：板子、韌體、封包率、增益
python ml/realtime.py                             # 即時跌倒偵測（浴室沒人時啟動，前 60 秒校正）
python ml/realtime.py --mode booth --calib-sec 25 # 展場模式（現場校正＋規則）
python ml/realtime.py --simulate data/raw/nb/S03b_20261201/csi.csv --from-sec 28   # 重播浴室真實資料
```

## 資料夾
| 路徑 | 內容 |
|---|---|
| `firmware/csi_recv_custom/` | 自製接收韌體（官方 esp-csi 由 setup 下載，不進 git） |
| `tools/` | 讀序列埠、錄製（`record_session.py`）、品質檢查、開機檢查 |
| `ml/` | 前處理、規則版、隨機森林、1D-CNN、評估、即時系統、品質閘門 |
| `app/` | 事件紀錄、每日統計、LLM 作息報告、家屬儀表板 |
| `config/` | 展場規則、品質閘門門檻、每日統計規則（`*.local.*` 放金鑰，不進 git） |
| `tests/` | pytest（合成資料） |
| `results/` | 初賽實驗結果（凍結）；`results/finals/` 是決賽補充實驗 |
| `docs/` | 進度紀錄 `progress.md`、決賽文件 `finals/`、說明書產生程式 `report/` |
| `data/`、`models/` | 原始資料與模型（不進 git，含受試者資料） |

開發脈絡與規則見 [`CLAUDE.md`](CLAUDE.md)；決賽進度見 [`docs/finals/HANDOFF.md`](docs/finals/HANDOFF.md)。

## 規定
- 不使用中國籍的開源模型、API 或 MCP 工具。跌倒模型是自己收資料、自己訓練的隨機森林；作息報告用 Anthropic Claude，沒網路時用規則版範本。
- 跌倒是在軟墊上模擬；系統不取代緊急救援，沒有警報不等於沒有跌倒。
