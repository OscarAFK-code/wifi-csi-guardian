# CLAUDE.md — wifi-csi-guardian（無鏡頭長輩居家守護）

Claude Code 每次開啟這個專案都會先讀這份檔案。原始完整計畫在 `docs/original_plan.md`，進度紀錄在 `docs/progress.md`。

> 🏁 **決賽（2026/12/19）工作中**：先讀 **`docs/finals/HANDOFF.md`**（現在做到哪、下一步）與 `docs/finals/plan.md`（完整計畫）。

## 使用者與溝通規則
- 使用者：資工系學生，C/C++ 基礎好，WiFi 感測是新手，正在邊做邊學。**一律用繁體中文**，簡潔、多舉例。
- 進入新階段時，先用 3～5 句話說明「這階段做什麼、為什麼」再動手；新概念先用生活比喻，再講技術，可以拿 C/C++ 類比。
- 每個階段都有 ✅ 成功標準，**沒達到就不要往下一階段**，先排除問題。
- 每完成一個階段，在 `docs/progress.md` 記錄：日期、做了什麼、實驗數據、問題與解法（之後直接拿來寫比賽報告）。

## 比賽
- 2026 全國 AI 專題創意競賽（國立臺南大學），大會專題類「資電領域組」。
- 報名截止 **2026/12/01**｜初賽 **2026/12/11**（作品、說明書、線上展示）｜決賽 **2026/12/19**（現場展示）。
- ✅ **2026/12/11 初賽通過**（全部 126 隊晉級）。決賽 **12/19（六）國立臺南大學府城校區中山體育館**（體育館展場，不是浴室）；至少 1 名隊員到場做現場報告；報到時間、展示規格、繳交期限會寄到組長信箱（含垃圾郵件匣）。複賽評分：初賽成績、完整性、說明展示表達能力。決賽準備：`docs/finals/HANDOFF.md`（進度）、`docs/finals/plan.md`（計畫）
- 評分重點：創新性、技術實作與 AI 深度、完整性、展示。**只接現成 API 會扣分**，必須自己收資料、自己訓練模型，做成能現場操作的系統。
- ⚠️ **禁止中國籍的開源模型及相關 API、MCP 工具**（DeepSeek、Qwen、GLM、Yi、Baichuan 等）。LLM 只能用 OpenAI / Anthropic Claude / Google Gemini API，或本機的 Llama / Gemma / Phi / Mistral。使用任何預訓練模型前先確認來源。
  - 待確認：ESP32 與 esp-csi 是樂鑫（中國公司）的硬體與工具鏈，不是 AI 模型，應該不受限制；建議寫信向主辦方取得書面確認。

## 作品定位
用兩片 ESP32-S3 讀 WiFi CSI，**不裝鏡頭**就能在浴室偵測跌倒與作息異常。
三層功能：① 即時跌倒警報（Telegram / LINE Messaging API；LINE Notify 已停止服務，不要用）② 活動狀態辨識 ③ LLM 根據一天的活動紀錄，寫作息報告給家人。
**最終模型：兩段式 Random Forest**（12/01 期末考最佳，`models/rf_S01+S02_to_S03+S03b.joblib`）；1D-CNN（PyTorch、`mps`）與規則版（動作指數 + 門檻）是對照組。

## 環境（重要）
- macOS（Apple Silicon）。專案在 `~/wifi-csi-guardian`，**隔離環境**：所有工具都在 `.env/` 裡（conda 環境 Python 3.11 + cmake + ninja、ESP-IDF release/v5.3、工具鏈），不使用 Homebrew，也不改 `~/.zshrc`。
- **每個指令前面都要先 source 環境**，因為每次 Bash 呼叫都是新的 shell：
  ```bash
  source ~/wifi-csi-guardian/activate.sh && <指令>
  ```
  activate.sh 會把 PATH 換成只有專案環境，所以 `brew`、`code` 這類系統指令在裡面找不到。
- 重裝環境：`bash setup_isolated.sh`（可重複執行）。

## 硬體（已確認）
- 兩片 **ESP32-S3（模組 S3-N16R8，16 MB Flash / 8 MB PSRAM）**，同款。
  - **A = 發射端**（MAC `d8:85:ac:d4:e9:28`），燒 `csi_send`，接行動電源或插座充電頭
  - **B = 接收端**（MAC `d8:85:ac:d3:cb:c8`），燒 **`firmware/csi_recv_custom`**（2026/11/28 起；原本是官方 `csi_recv`），接 Mac
  - 兩片都用 `idf.py set-target esp32s3`
- 序列埠：**`/dev/cu.usbserial-A5069RR4`**（兩片的名稱一樣，因為一次只接一片到 Mac）。一律插 **UART 孔**（會出現 `usbserial-…`）；另一個孔是晶片原生 USB（`usbmodem…`），不要用。
- 天線：PCB 天線在模組下方的黑色凸出區（另有 IPEX 接頭，未接外接天線；目前走 PCB 天線，RSSI 正常）。擺放：直立、天線朝上、模組正面相對、天線 30 cm 內避開金屬。
- 燒錄前要先跟使用者確認現在插的是哪一片板子。燒錄失敗：按住 BOOT → 按 RST → 放開 BOOT，或加 `-b 115200`。
- 行動電源可能因為電流太小而自動斷電：每秒筆數突然變 0 時先檢查電源。

## CSI 資料格式（ESP32-S3 實測）
- 頻道 11、HT40（secondary below）、ESP-NOW 廣播、發射端 MAC `1a:00:00:00:00:00`。`id` 欄位 = **A 的封包流水號**（跳號 = 遺失）。
- **csi_recv_custom（現在用的）**：**1500000 baud**。每行 `CSI_DATA,<26 個欄位>,"[...]"`，表頭：
  `type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,local_timestamp,ant,sig_len,rx_format,agc_gain,fft_gain,len,first_word,data`
  - 陣列長度 **256 = 只有 HT-LTF**（128 個子載波，有效約 110 個），**原始 int8**。每兩個數字：先虛部、再實部。
  - 開機後前 100 筆（約 1 秒）用來算增益基準然後**鎖定**，這段不輸出，會印 `gain locked: agc_gain X, fft_gain Y`。**開機那 1 秒浴室要沒人、不要碰板子**。做法：板子擺好、人都出來、門關好後，在門外 Mac 上跑 `tools/b_reset.py`（用 RTS 遠端重開 B，結果記在 `data/raw/<日期>/gain_lock.log`）。開序列埠、跑工具都**不會**重開 B；拔 USB、按 RST、燒錄、Mac 睡眠斷電才會。
  - ⚠️ **部分封包整包振幅剛好 ×2 或 ×½（「跳檔」，各次錄音 0～25%）**，標頭欄位看不出來；不只放音樂時有，推測是接收端內部縮放在兩個檔位間切換（原因待查）。分析一律先用 `csi_common.normalize_packets()`（每封包除以自己的平均振幅）；沒人時的動作指數：原始 10.1 → 正規化 2.3%。
  - 不再每筆印 gain 行，gain 改在行內。每筆約 900 B，序列埠可容納約 167 筆/秒。
- 官方 csi_recv（舊資料）：921600 baud，24 個欄位（沒有 agc_gain/fft_gain），陣列 384 = LLTF 128 + HT-LTF 256，數值乘過 `compensate_gain`，每行前面另有一行 `compensate_gain x, agc_gain y, fft_gain z`。
- `tools/csi_common.py` 依欄位數自動判斷是哪一版，並自動選 HT-LTF。**兩版的資料不能混用**。

## 韌體狀態與已知問題
1. ✅ **封包率**（2026/11/28 修好）：官方版 921600 baud 被塞滿，B 收到 69 筆/秒、遺失 24% → csi_recv_custom @ 1.5 Mbaud：**88.6 筆/秒、遺失 2.6%**，序列埠只用到 53%。
2. ✅ **增益鎖定、原始值**（2026/11/28 修好）：`CONFIG_FORCE_GAIN=1`、不乘 `compensate_gain`、只輸出 HT-LTF。改版前 AGC 30～45、FFT -25～+20 會跳 → 改版後固定。
3. ⚠️ **不要用 2000000 baud**：esptool 在 2M 讀 flash 正常，但 ESP-IDF 的輸出（連 bootloader）有 34～42% 亂碼，原因未明；3M 連 esptool 都失敗。FT232R 能穩定用的速度：921600、1500000。
4. 待改善（不急）：剩下 2.6% 遺失，推測是 ESP-NOW 廣播沒有重傳造成的空中遺失（未驗證）；A 實際只送 91 筆/秒（`csi_send` 用 `usleep(10 ms)`），要到 100 筆要改 A 的韌體。
- 改韌體的規則：在 `firmware/csi_recv_custom/` 上改並 commit（`firmware/esp-csi/` 是官方原始碼，不進 git）。改了韌體就要用 `tools/rate_diag.py` 重新驗證封包率、亂碼、增益，**之前收的資料可能不能和之後的混用**，要在 progress.md 註明。燒錄：`cd firmware/csi_recv_custom && idf.py -p /dev/cu.usbserial-A5069RR4 flash`。
- ⚠️ 2026/11/30 發現 B 被別人用 Arduino IDE 燒成別的程式（已備份到 `data/raw/20261130/`、已燒回）。**B 完全沒輸出、等不到 `gain locked` 時**：先 `esptool.py read_mac` 確認是哪一片，再 `verify_flash` 比對 `build/flash_args` 的三個檔；ROM 開機訊息照樣會出現，不能當成韌體正常的證據。請組員不要拿 A、B 去燒別的程式。

## 工具程式（tools/）
| 檔案 | 用途 | 互動？ |
|---|---|---|
| `csi_common.py` | 解析、振幅、保護頻帶 mask、動作指數；沒抓到表頭時自動套用上面的 S3 表頭 | — |
| `csi_rate.py` | 每秒筆數、遺失率、RSSI、AGC/FFT | 持續輸出，Ctrl+C 結束（Claude 可用 `perl -e 'alarm 8; exec @ARGV' python -u ...` 跑幾秒） |
| `qc.py` | 單項品質檢查：筆數、掉包、跳檔封包、增益、和 b01 的倍數（b06 看 95 百分位）、每 4 秒變化 | — |
| `b_reset.py` | 從 Mac 遠端重開 B、等增益鎖定、記到 gain_lock.log；`--delay 15` 倒數後才重開 | 人要在浴室外（Claude 可以跑） |
| `rate_diag.py` | 韌體驗證：A 發送率、B 遺失率、序列埠用量、亂碼、增益是否固定；`-t 秒數`、`--save` 存原始位元組、`--load` 重新分析 | — |
| `csi_live.py` | 即時熱圖 + 動作指數（matplotlib 視窗） | **GUI，請使用者自己在終端機執行** |
| `csi_logger.py` | 錄一段存 CSV：`-n 名稱 -t 秒數 --note` | 有倒數 |
| `bath_session.py` | 浴室可行性測試 b01～b10，Mac `say` 語音提示；`--only b07`、`--prep 20`、`--seconds` | **需要按 Enter，請使用者自己執行** |
| `analyze.py` | 封包率、掉包率、動作指數統計 + 每檔一張 png | — |
| `record_session.py` | **正式收訓練資料**：語音帶動作，語音時間表＝標籤；開頭自動重開 B 校正增益；CSI 用背景執行緒整場連續錄。`--bath --session --subjects P1,P2,P3`、`--blocks` 補錄、`--speed 0.3` 試跑、`--no-serial` 不接板子 | **需要按 Enter，請使用者自己執行** |
| `check_session.py` | 錄完一個 session 的檢查：品質、各類別量、跌倒尖峰對齊（輸出 `labels_aligned.csv`，訓練用這個）、形狀相關、`check.png`／`check_falls.png` | — |

### 訓練與評估（ml/，2026/12/01 起）
一律在專案根目錄用 `python ml/<檔名>.py` 執行。前處理結果存 `data/processed/<浴室>/<session>.npz`（不進 git）；結果存 `results/`（進 git，報告用）。
| 檔案 | 用途 |
|---|---|
| `prep.py` | `csi.csv` → npz：114 個有效子載波（`VALID_SC` 寫死）、每封包正規化 ×100、用 B 的 `local_ts` 內插成 100 Hz。也放因果平滑、動作指數等**即時系統要共用的函式**。新 session：`python ml/prep.py data/raw/nb/S02_<日期>`（要先跑過 `check_session.py`） |
| `dataset.py` | `load_session("S01", smooth=)`：每點類別、跌倒事件（弱對齊的重新找尖峰、標 `weak`）、`make_windows()` 切 2 秒視窗 |
| `events.py` | 事件層級評估（所有模型共用）：跌倒召回率、平常誤報次/小時；15 秒內的警報算一次 |
| `rule_baseline.py` | 規則版 A（只看尖峰）／B（尖峰 → 不動）：`--train S01 --test S02`、`--train S01 --loso`（留一人） |
| `features.py` | (A) 2 秒視窗的 36 個手工特徵（motion／profile／freq／shape，`--context` 再加過去 10 秒） |
| `candidates.py` | (B) 兩段式跌倒：動作指數尖峰當候選（≥ 校正值 3.5 倍），算尖峰前後 11 秒的 33 個特徵 |
| `train_rf.py` | Random Forest：(A) 5 類活動辨識 (B) 兩段式跌倒警報（門檻只用訓練資料內部留一人選）。`--train S01 --loso`、`--train S01 --test S02`；跨 session 時模型存 `models/rf_*.joblib` |
- 校正（`dataset.calibration`）＝開頭沒人那段裡最安靜的 20 秒；這 20 秒不拿來訓練或評估。
- **跌倒警報用兩段式 (B)**，不要用 5 類視窗直接判：2 秒內跌倒和快速坐下長得一樣，要看倒下後 2.5～7.5 秒。
| `cnn.py` | 1D-CNN 的模型、輸入、訓練（即時推論也用）。輸入 = (子載波 − 校正) ÷ 10 + 動作指數通道；(A) WindowCNN、(B) FallCNN |
| `train_cnn.py` | 1D-CNN，和 `train_rf.py` 同樣兩個任務、同樣的評估，約 1.5 分鐘。跨 session 時模型存 `models/cnn_*.pt` |
| `compare.py` | `python ml/compare.py S01_loso`：規則版／RF／CNN 整理成表格 + `results/compare_<名稱>.png` |
| `drift_check.py` | 錄新 session 前：`csi_logger.py -n preXX_empty -t 60` 錄沒人 → `python ml/drift_check.py <csv>` 和 S01 比形狀（相關 ≥ 0.95）與波動（0 次候選尖峰）。12/01 靠它抓到 A 放錯（0.775 → 改回 0.987） |
| `realtime.py` | **即時跌倒偵測**（demo 用）：`python ml/realtime.py`（GUI，請使用者在終端機執行；浴室沒人才啟動，前 60 秒校正）；`--simulate <csv> --speed 10 --snapshot x.png` 不接板子測畫面；Telegram 用環境變數 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` |
| `realtime_check.py` | 重播驗證：`python ml/realtime_check.py S03 S03b`，即時 6/12 vs 離線 7/12、候選 P 差中位數 ≤ 0.003 |
| `report_figs.py` | 報告用的圖 → `docs/report/fig_*.png`；說明書用 `/usr/bin/python3 -E docs/report/build_report.py`（官方範本 → `作品說明書.docx`） |
- Python 環境（ESP-IDF 的 venv）：numpy、matplotlib、scikit-learn 1.9.1（scipy 1.17.1）、PyTorch 2.15（`mps` 比 CPU 快 25 倍）。裝新套件一律先 `pip freeze` 當 constraints（`pip install -c <freeze 檔>`），不要動到 ESP-IDF 的套件版本。
- ⚠ **開發／測試規則**：S01 留一人 = 開發集（調架構用）；**架構在 2026/12/01 凍結**（規則版參數、RF 特徵、候選 K=3.5、CNN 輸入「子載波 + 動作指數」與超參數）。S02 是真正的考卷，跑出來的結果直接寫進報告，不要看了 S02 再回頭改架構；真的要改，報告必須註明 S02 已經被看過。

- 所有讀序列埠的工具預設 **1500000 baud**（配合 csi_recv_custom）；讀官方韌體要加 `-b 921600`。
- CSV 欄位：`t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw`（`id` = A 的流水號，2026/11/28 b01 起才有），第一行是 `# name=... note=...`。csi_recv_custom 的 `comp_gain` 是空的（None）。資料存 `data/raw/<YYYYMMDD>/`。
- `analyze.py` 同時列「正規化動作指數」（主要看這個，單位 %）和「原始動作指數」（對照）；png 畫的是正規化的。
- 需要使用者按鍵、會開視窗、或要使用者在浴室做動作的程式，**不要自己執行**，請使用者在自己的終端機跑，再把輸出貼回來。

## 目前進度（2026/12/12）
- ✅ 報名（12/01）→ ✅ 初賽通過（12/11）→ ⏳ **決賽 12/19**，照 `docs/finals/plan.md` 準備、進度看 `docs/finals/HANDOFF.md`。最大風險：模型只在一間浴室訓練，展場是體育館（開放空間、人多、WiFi 擁擠）
- 繳交的說明書 = 12/01 22:47 版（已知小問題：表 7 第三列不是官方評分面向「跨域整合與團隊協作」、沒有目錄頁）；含組員姓名，不進 git

### 12/01 以前的進度紀錄
- 🔄 **2026/11/30 決定：換到新浴室，從頭收資料、從頭訓練**。完整計畫（盤點、時程、session 設計、風險）在 **`docs/plan_new_bathroom.md`**，照它做。家裡浴室的資料只當可行性證據，**不拿來訓練**。
- ✅ 階段 0：環境、燒錄、CSI 正常輸出
- ✅ 階段 1：書桌測試，揮手時熱圖有明顯變化
- ✅ 韌體修改（csi_recv_custom，2026/11/28）：88.6 筆/秒、遺失 2.6%、增益鎖定、0 亂碼（詳見 progress.md）
- ⏳ **浴室可行性測試（Go / No-Go）**，用 csi_recv_custom 錄：組員要先確認浴室行不行，再決定要不要繼續這個主題。用 `bath_session.py` 錄 b01～b10，再用 `analyze.py` 判斷：
  - 進度（2026/11/28 session1，**家裡的浴室**，b01～b10 已錄完，b09/b10 筆電放回原位補錄）：走動 2.15 倍 ✅、淋浴區 2.35 倍 ✅、b09/b01 0.89 倍 ✅、b10/b02 1.16 倍 ✅、b07 尖峰→低平 ✅ → **Go 條件全部通過，建議 Go**，等組員決定。到學校浴室要再測 b01/b02/b03/b07
  - 待查：23:43 移動筆電後掉包從 0.5～8% 變成 9～18%，放回原位也沒降；已排除 A 和人／手機靠近 B。詳見 progress.md「掉包調查」
- **下次從這裡開始**（2026/11/30 使用者決定今天一次做完，細節見 `docs/plan_new_bathroom.md` 第 3、4 節）：
  1. 新浴室擺位：畫平面圖、貼膠帶、拍照；A 接插座
  2. 浴室沒人時 `b_reset.py` → `rate_diag.py -t 10`：每秒 ≥ 85 筆、掉包 ≤ 5% 才往下
  3. 快速可行性：`bath_session.py --only b01,b02,b03,b07 --day <代號>_<日期>`，Go 條件同下
     - 11/30 第一次擺位（浴室代號 `nb`，資料 `data/raw/nb_20261130/`）：A 淋浴區左下、B 在馬桶上 → b03 1.5 倍 ❌、**b07 最高只有 5.7 ❌**
     - ✅ **12/01 第二次擺位（現在的擺位，收資料期間不能再動）**：A 淋浴區左上角、B 門邊、60 cm、壓克力門固定；增益 44/−26、RSSI −51；b02 3.1 倍、b03 3.3 倍、b07 尖峰 → 低平 → **Go**（資料 `data/raw/nb_20261130_pos2/`）
  4. 試跑 `record_session.py --speed 0.3` → 正式 S01、S02、S03（**每個 session 3 人都做**，session 之間休息、換順序）；每個 session 錄完 Claude 跑 `check_session.py`
     - ✅ 試跑 OK（12/01 00:33）；✅ **S01 收完**（12/01 00:45～01:25，`data/raw/nb/S01_20261201/`，14 區塊 0 作廢、18 次跌倒、對齊 12/18、增益 46/−32）
     - ⚠ record_session **一定要在終端機分頁裡跑**（對話框用 `!` 執行沒辦法按 Enter）；建議加 `--prep 20`
     - 🔄 **12/01 01:40 使用者決定**：今晚只收 S01；**S02 改到另一天**（3 人，`--subjects P2,P3,P1`）；**S03 只錄 1 個人**當期末考（最好是沒錄過的 P4，`--subjects P4`）
     - 評估方式：主要結果 = S01 ↔ S02 互測（跨天，各 18 次跌倒）；期末考 = S01+S02 訓練、S03 測試（只有 6 次跌倒，數字跳動大，報告要註明）；另做學習曲線（1 vs 2 個 session）
     - 下次錄 S02 前：板子、壓克力門、軟墊位置不能動；Claude 先跑 `b_reset.py` + `rate_diag.py`，並比對「沒人」的形狀和 S01 開頭（相關 < 0.95 → 板子被動過，先處理）
     - ✅ 12/01 17:50 S02 前檢查通過：B 又被燒成 Arduino 程式（已備份、燒回）；A 放錯位置 → 改回後形狀相關 0.987、90.3 筆/秒、遺失 0.8%、增益 47/−34
     - 乾區軟墊放在 A–B 連線上；開頭／結尾沒人時門狀態一樣、門外的人離 B 遠一點
  5. 12/01 報名截止；備份 `data/raw/20261128/` 到雲端硬碟（不在 git 裡）
  6. Claude 接著寫：規則版、前處理、RF、1D-CNN（S01 ↔ S02 互測為主，S01+S02 → S03 期末考）
     - ✅ **前處理 + 規則版**（12/01，先用 S01）：規則 B「尖峰 → 不動」比只看尖峰的誤報少 2～9 倍；但留一人只抓到 7/18、19 次/小時，門檻換人就不準 → 需要 ML。細節見 progress.md
     - 發現：靜止、躺著、沒人的動作指數一樣（0.7～1.0 倍），要靠子載波形狀分；6 次弱跌倒有 4 次是往後倒（安全規定讓它變慢動作）；P1 躺著不夠靜止
     - ✅ **Random Forest**（12/01，S01 留一人）：兩段式跌倒 **13/18、9.4 次/小時、F1 0.74**（規則 B：7/18、18.9、0.41）；活動狀態 5 類 macro F1 0.49（still↔active、lying 最難）。細節見 progress.md
     - ✅ **1D-CNN**（12/01，S01 留一人）：兩段式 13/18、但 51.9 次/小時（F1 0.39）；活動 macro F1 0.48。in-sample AUC 1.000 → 不是 bug，是資料少、過度擬合。**目前 RF 最好**；S02 後做學習曲線看 CNN 會不會追上
     - ✅ **S02 收完**（12/01 17:53～18:35，`data/raw/nb/S02_20261201/`，14 區塊 0 作廢、18 次跌倒、對齊 14/18、增益 35/+24）。⚠ 坐馬桶時掉包 43%（S01 3%）、沒人雜訊大 50%
     - ✅ **跨天測試**（架構沒改）：RF 兩段式 S01→S02 4/18、F1 0.32；S02→S01 13/18、41 次/小時、F1 0.49；CNN 0/18 和 6/18；規則 B 兩邊 F1 0.41。原因：S02 的動作指數÷校正整體大 1.4～1.5 倍（still 3.3 倍），門檻搬不過去；候選 AUC 仍有 0.87／0.93。細節見 progress.md
     - ⚠ **S02 代號已修正**（錄製時寫錯）：P2→P1、P3→P4（新受試者）、P1→P3。受試者：P1、P3 在 S01+S02；P2 只在 S01；P4 只在 S02。**同一個人在不同 session 一定用同一個代號**，開錄前先確認順序
     - ✅ 合併訓練 `ml/multi_session.py S01 S02`：RF 兩段式 同一天 0.49／另一天 0.48／**兩天合併 0.53**；活動 0.49／0.32／0.50。S02 本身難（同一天 0.23）
     - ❌ 尺度基準改「沒人中位數」（`CALIB_MI=empty_median`）沒比較好（0.47），不採用
     - 🔒 **最終版凍結（12/01 晚，看 S03 之前）**：12/01 架構不變、最終模型 = S01+S02 合併訓練、期末考 = S03（P1、P3）
     - ✅ **S03 收完**（19:17～19:54，`data/raw/nb/S03_20261201/`，P1 淋浴區跌倒作廢 → 9 次跌倒、對齊 4/9、弱 5 次；89.3 筆/秒、掉包 1.7%、增益 49/−32、結尾 vs 開頭 0.987）
     - ✅ **S03b 補錄**（19:56～20:01，`data/raw/nb/S03b_20261201/`，P1 淋浴區跌倒 ×3，`--no-reset` 沿用增益 49/−32、對齊 3/3、尖峰 5.0～7.4 倍、和 S03 形狀相關 0.993）→ **期末考 = S03 + S03b，共 12 次跌倒**
     - ✅ **期末考**（S01+S02 → S03+S03b，12 次跌倒、平常 21 分鐘）：**RF 兩段式 7/12、5.7 次/小時、F1 0.67（最終版）**；CNN 10/12 但 90.9 次/小時（F1 0.11）；規則 B 2/12（F1 0.25）；活動 RF macro F1 0.32（「沒人」認不出來，尺度漂移）。學習曲線：只用 S01 0.63／只用 S02 0.43／合併 0.67。模型 `models/rf_S01+S02_to_S03+S03b.joblib`（門檻 0.40）。細節見 progress.md
     - ✅ **報名準備**（12/01 晚，23:59 截止）：組別 = 大會專題類／資電領域組；說明書 `docs/report/作品說明書.docx`（官方範本）；即時系統 `ml/realtime.py` 完成、重播驗證通過；demo 腳本 `docs/report/demo_script.md`。影片 2～3 分鐘交連結
     - ⚠ **demo 第一次拍攝（20:44）兩次跌倒都沒有警報**：(1) 讀取執行緒碰到亂碼行（OverflowError）就當掉 → 已修；(2) demo 的跌倒是「走動中倒下、倒下後只安靜 4～6 秒」，訓練資料是「站定才倒、倒下後完全不動」→ RF 最高只給 0.11；CNN 在走動時連續誤報 9 次，所以不換模型。重拍：站定 3 秒 → 慢慢倒 → 完全不動 15 秒、拍攝的人不站門口
     - ✅ **demo 第四次（21:25）觸發**：站定 5 秒 → 一次倒下 → 不動，P 0.69、倒下後 8 秒警報、0 次誤報（`realtime_212330.csv`）。第二、三次失敗原因：分段倒下、勾到 USB 線讓 B 重開
     - S02 注意（新）：按完 Enter 就馬上離開門口——S01 開頭沒人的前 30 秒動作指數偏高，推測是門外的人太靠近 B
  - 呼吸驗證改成加分項目，時間夠再做
  - 錄製時：**筆電放浴室外的固定位置、整場不要移動**（移到 B 旁邊就會明顯改變訊號）；不放音樂／串流、手機飛航模式、門與雜物位置固定；每錄完一項用 `tools/qc.py <檔案>` 檢查（Claude 可用背景監看資料夾自動跑）
  - Go 條件（用**正規化**動作指數）：走動 vs 沒人 ≥ 2 倍（b02 vs b01）；淋浴區也偵測得到（b03 vs b01）；重錄結果接近（b10 vs b02、b09 vs b01）；b07 的圖看得出「尖峰 → 低平」
  - 只有淋浴區失敗 → 不換主題，限縮在乾區或調整擺位
- 之後：正式收訓練資料 → 前處理 → 訓練 → 即時系統 → 儀表板 / LLM 報告
- 紀錄原則（使用者要求，比賽報告要用）：每次修改都要記下「改了什麼、為什麼、修改前後的實測數據、走過的錯路與更正」，寫進 progress.md，並用 git commit 保留每一步；原始量測檔存在 `data/raw/<日期>/`。

## 浴室擺位
不同浴室的**資料不能混用**（環境不同，CSI 形狀完全不一樣），每個 session 都要註明在哪一間：
- **新浴室**（代號 `nb`，2026/11/30 起，正式訓練資料和模型都在這裡做）：長方形；左邊淋浴區（蓮蓬頭在上牆），中間壓克力乾濕分離門（狀態固定），右邊上牆依序是洗手台、馬桶，門在右下。**A 在淋浴區左上角、B 在門邊的牆，都 60 cm**，連線對角斜穿兩區空地（12/01 第二次擺位）。平面圖檔待補（`docs/bath_layout_nb.png`）；資料存 `data/raw/nb/S01_<日期>/`。
- **學校浴室**：浴室全乾、不開水。中間有壓克力乾濕分離門；左邊淋浴區，右邊馬桶與洗手台，門在右側。A 在淋浴區離門最遠的角落，B 在門邊；連線斜穿整間浴室。
- **家裡浴室**（2026/11/28 session1 在這裡測；手繪圖 `docs/bath_layout_home_20261128.webp`）：門在上方牆右側，B 在右上角門邊；下方牆由左到右是 A（左下角）、蓮蓬頭、洗手台、馬桶（右下角）。A → B 斜穿整間。兩片都高 60 cm。
- 共同原則：兩片高 60～80 cm、直立、天線朝上、正面相對。B 用 USB 延長線拉到**浴室外**的 Mac，Mac 和人等待的位置固定。
- **收訓練資料期間板子位置、高度、方向絕對不能變**（膠帶標記 + 照片）。

## 訓練資料原則（之後用）
- **依 session 切分訓練 / 驗證 / 測試，不可隨機打散**（相鄰視窗幾乎一樣，會讓準確率虛高）。至少 4 個 session，在不同天或時段收。
- 多樣性比數量重要：要換人（2～3 人）、換位置（馬桶前、洗手台、淋浴區）、換跌倒方向與速度；板子與韌體設定則固定。
- 要收「**困難負樣本**」：快速坐下、彎腰撿東西、蹲下、坐在地上、快速轉身，用來降低誤報。
- 跌倒只有約 1 秒：切視窗時「包含跌倒瞬間就標跌倒」，不要用多數決把它刷掉。
- 評估看混淆矩陣與各類別 F1，**跌倒的召回率最重要**；做學習曲線（1 / 2 / 3 個 session 訓練）確認資料量是否足夠。
- 浴室不開鏡頭，標註用鍵盤或語音時間表；鏡頭骨架（MediaPipe）只在客廳當加分項目。
- 前處理的濾波在訓練和即時推論必須完全一致（不要訓練用 `filtfilt`、推論用因果濾波）。每封包正規化（`normalize_packets`）也一樣，兩邊都要做。

## 安全
- 模擬跌倒一定要**地板乾燥、鋪軟墊、慢慢倒**；不要在硬磁磚上真的摔。
- 電腦和插座放在浴室門外；板子不防水，不要碰到潮濕的表面。
- 受試者要簽簡單的同意書，註明不保存影像。

## Git
- `.env/`、`firmware/esp-csi/`、`data/raw/`、`build/` 不進 git（見 `.gitignore`）。資料另外備份（雲端硬碟），需要時再考慮 Git LFS。
- 倉庫 2026/12/01 改為 **public**（使用者決定，給評審與組員看）。公開前已掃過全部歷史：沒有金鑰、電話、組員姓名、學生證；commit 作者 email 保留原樣（使用者決定）。**之後任何 commit 都會公開**：Telegram token、個資、報名文件、受試者真名絕對不能進 git。
