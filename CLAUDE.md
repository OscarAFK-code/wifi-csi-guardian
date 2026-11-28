# CLAUDE.md — wifi-csi-guardian（無鏡頭長輩居家守護）

Claude Code 每次開啟這個專案都會先讀這份檔案。原始完整計畫在 `docs/original_plan.md`，進度紀錄在 `docs/progress.md`。

## 使用者與溝通規則
- 使用者：資工系學生，C/C++ 基礎好，WiFi 感測是新手，正在邊做邊學。**一律用繁體中文**，簡潔、多舉例。
- 進入新階段時，先用 3～5 句話說明「這階段做什麼、為什麼」再動手；新概念先用生活比喻，再講技術，可以拿 C/C++ 類比。
- 每個階段都有 ✅ 成功標準，**沒達到就不要往下一階段**，先排除問題。
- 每完成一個階段，在 `docs/progress.md` 記錄：日期、做了什麼、實驗數據、問題與解法（之後直接拿來寫比賽報告）。

## 比賽
- 2026 全國 AI 專題創意競賽（國立臺南大學），大會專題類「資電領域組」。
- 報名截止 **2026/12/01**｜初賽 **2026/12/11**（作品、說明書、線上展示）｜決賽 **2026/12/19**（現場展示）。
- 評分重點：創新性、技術實作與 AI 深度、完整性、展示。**只接現成 API 會扣分**，必須自己收資料、自己訓練模型，做成能現場操作的系統。
- ⚠️ **禁止中國籍的開源模型及相關 API、MCP 工具**（DeepSeek、Qwen、GLM、Yi、Baichuan 等）。LLM 只能用 OpenAI / Anthropic Claude / Google Gemini API，或本機的 Llama / Gemma / Phi / Mistral。使用任何預訓練模型前先確認來源。
  - 待確認：ESP32 與 esp-csi 是樂鑫（中國公司）的硬體與工具鏈，不是 AI 模型，應該不受限制；建議寫信向主辦方取得書面確認。

## 作品定位
用兩片 ESP32-S3 讀 WiFi CSI，**不裝鏡頭**就能在浴室偵測跌倒與作息異常。
三層功能：① 即時跌倒警報（Telegram / LINE Messaging API；LINE Notify 已停止服務，不要用）② 活動狀態辨識 ③ LLM 根據一天的活動紀錄，寫作息報告給家人。
**主要模型已決定：PyTorch 1D-CNN，在 Mac 上訓練（Apple Silicon 可用 `mps`）。** Random Forest 當基準，規則版（動作指數 + 門檻）當對照組。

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
  - **B = 接收端**（MAC `d8:85:ac:d3:cb:c8`），燒 `csi_recv`，接 Mac
  - 兩片都用 `idf.py set-target esp32s3`
- 序列埠：**`/dev/cu.usbserial-A5069RR4`**（兩片的名稱一樣，因為一次只接一片到 Mac）。一律插 **UART 孔**（會出現 `usbserial-…`）；另一個孔是晶片原生 USB（`usbmodem…`），不要用。
- 天線：PCB 天線在模組下方的黑色凸出區（另有 IPEX 接頭，未接外接天線；目前走 PCB 天線，RSSI 正常）。擺放：直立、天線朝上、模組正面相對、天線 30 cm 內避開金屬。
- 燒錄前要先跟使用者確認現在插的是哪一片板子。燒錄失敗：按住 BOOT → 按 RST → 放開 BOOT，或加 `-b 115200`。
- 行動電源可能因為電流太小而自動斷電：每秒筆數突然變 0 時先檢查電源。

## CSI 資料格式（ESP32-S3 實測）
- 每行：`CSI_DATA,<24 個欄位>,"[...]"`；表頭：
  `type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data`
- 頻道 11、HT40（secondary below）、ESP-NOW、發射端 MAC `1a:00:00:00:00:00`。
- 陣列長度 **384** = LLTF（前 128 個數字，幾乎全是 0/±1，沒用）+ **HT-LTF（第 128～383 個數字 → 128 個子載波，有效約 110 個）**。每兩個數字：先虛部、再實部。`tools/csi_common.py` 會自動選 HT-LTF。
- 每行 CSI 前面有一行 `I (...) csi_recv: compensate_gain x, agc_gain y, fft_gain z`，parser 會抓下來，logger 會存進 CSV。

## 已知問題（收訓練資料前要修）
1. **封包率只有約 60～79 筆/秒**（目標 90～100）：921600 baud 約 92 KB/s，**已實測確認用滿**（2026/11/28：A 實際發送 91 筆/秒，B 只印出 69 筆，遺失 24%）。每筆約 1340 B（CSI 行約 1256 B + gain 行 84 B），長度隨 compensate_gain 變動，所以封包率也會跟著浮動。修法：baud 提高到 2000000（USB 轉序列晶片看起來是 FTDI），並少印沒用的資料（LLTF 段、每筆的 gain log）。
2. **AGC 增益沒鎖定、而且輸出前已乘上補償值**：`csi_recv/main/app_main.c` 中 `CONFIG_GAIN_CONTROL=1`、`CONFIG_FORCE_GAIN=0`，而且 printf 輸出的是 `(int16_t)(compensate_gain * buf[i])`（compensate_gain ≈ 0.17），解析度損失約 80%。修法：`CONFIG_FORCE_GAIN=1` 鎖定增益，移除 `compensate_gain *`，輸出原始 int8。
3. 修改韌體時，**先把 `csi_recv` 複製成 `firmware/csi_recv_custom/` 再改**，並納入 git（`firmware/esp-csi/` 是官方原始碼，不進 git）。改了韌體就要重新驗證封包率，**之前收的資料可能不能和之後的混用**，要在 progress.md 註明。

## 工具程式（tools/）
| 檔案 | 用途 | 互動？ |
|---|---|---|
| `csi_common.py` | 解析、振幅、保護頻帶 mask、動作指數；沒抓到表頭時自動套用上面的 S3 表頭 | — |
| `csi_rate.py` | 每秒筆數、RSSI、AGC | 持續輸出，Ctrl+C 結束 |
| `csi_live.py` | 即時熱圖 + 動作指數（matplotlib 視窗） | **GUI，請使用者自己在終端機執行** |
| `csi_logger.py` | 錄一段存 CSV：`-n 名稱 -t 秒數 --note` | 有倒數 |
| `bath_session.py` | 浴室可行性測試 b01～b10，Mac `say` 語音提示；`--only b07`、`--prep 20`、`--seconds` | **需要按 Enter，請使用者自己執行** |
| `analyze.py` | 封包率、掉包率、動作指數統計 + 每檔一張 png | — |

- CSV 欄位：`t_host,local_ts,rssi,agc_gain,fft_gain,comp_gain,raw`，第一行是 `# name=... note=...`。資料存 `data/raw/<YYYYMMDD>/`。
- 需要使用者按鍵、會開視窗、或要使用者在浴室做動作的程式，**不要自己執行**，請使用者在自己的終端機跑，再把輸出貼回來。

## 目前進度（2026/11/28）
- ✅ 階段 0：環境、燒錄、CSI 正常輸出
- ✅ 階段 1：書桌測試，揮手時熱圖有明顯變化
- ⏳ **浴室可行性測試（Go / No-Go）**：組員要先確認浴室行不行，再決定要不要繼續這個主題。用 `bath_session.py` 錄 b01～b10，再用 `analyze.py` 判斷：
  - Go 條件：走動 vs 沒人的動作指數 ≥ 2 倍（b02 vs b01）；淋浴區也偵測得到（b03 vs b01）；重錄結果接近（b10 vs b02、b09 vs b01）；b07 的圖看得出「尖峰 → 低平」
  - 只有淋浴區失敗 → 不換主題，限縮在乾區或調整擺位
- 之後：修韌體（上面的已知問題）→ 正式收訓練資料 → 前處理 → 訓練 → 即時系統 → 儀表板 / LLM 報告

## 浴室擺位
- 浴室全乾、不開水。中間有壓克力乾濕分離門；左邊淋浴區，右邊馬桶與洗手台，門在右側。
- A 在淋浴區離門最遠的角落，B 在門邊；連線斜穿整間浴室。兩片高 60～80 cm、直立、天線朝上、正面相對。B 用 USB 延長線從門縫拉到門外的 Mac。
- **收訓練資料期間板子位置、高度、方向絕對不能變**（膠帶標記 + 照片）。

## 訓練資料原則（之後用）
- **依 session 切分訓練 / 驗證 / 測試，不可隨機打散**（相鄰視窗幾乎一樣，會讓準確率虛高）。至少 4 個 session，在不同天或時段收。
- 多樣性比數量重要：要換人（2～3 人）、換位置（馬桶前、洗手台、淋浴區）、換跌倒方向與速度；板子與韌體設定則固定。
- 要收「**困難負樣本**」：快速坐下、彎腰撿東西、蹲下、坐在地上、快速轉身，用來降低誤報。
- 跌倒只有約 1 秒：切視窗時「包含跌倒瞬間就標跌倒」，不要用多數決把它刷掉。
- 評估看混淆矩陣與各類別 F1，**跌倒的召回率最重要**；做學習曲線（1 / 2 / 3 個 session 訓練）確認資料量是否足夠。
- 浴室不開鏡頭，標註用鍵盤或語音時間表；鏡頭骨架（MediaPipe）只在客廳當加分項目。
- 前處理的濾波在訓練和即時推論必須完全一致（不要訓練用 `filtfilt`、推論用因果濾波）。

## 安全
- 模擬跌倒一定要**地板乾燥、鋪軟墊、慢慢倒**；不要在硬磁磚上真的摔。
- 電腦和插座放在浴室門外；板子不防水，不要碰到潮濕的表面。
- 受試者要簽簡單的同意書，註明不保存影像。

## Git
- `.env/`、`firmware/esp-csi/`、`data/raw/`、`build/` 不進 git（見 `.gitignore`）。資料另外備份（雲端硬碟），需要時再考慮 Git LFS。
- 倉庫設為 **private**。
