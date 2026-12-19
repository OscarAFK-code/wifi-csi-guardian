# 決賽工作交接（接手的人先讀這份）

> 完整計畫：[`docs/finals/plan.md`](plan.md)（W1～W9、取捨順序、當天清單）。
> 這份檔案只記「現在做到哪、下一步做什麼、要注意什麼」。**每次停下來前都要更新這份並 push。**
> 最後更新：2026/12/16 凌晨（W7 測試／CI／REPRODUCE、W8 詢答手冊、當天清單、解說稿與海報更新 W3；全部分支合進 `finals/integration` 並**已合回 main**）

## 怎麼接手（給下一個 Claude Code / 組員）
1. `git clone https://github.com/OscarAFK-code/wifi-csi-guardian.git`（12/15 起決賽工作都推在這裡；MickXie 已是協作者。之前暫用的 fork `MickXie/wifi-csi-guardian` 不再更新）
2. 讀 `CLAUDE.md` → `docs/finals/plan.md` → 本檔「待辦」那節，從第一個 ⏳ 接著做
3. 對 Claude Code 說：「讀 docs/finals/HANDOFF.md，接著做」

## 兩台電腦的分工
| 電腦 | 有什麼 | 做什麼 |
|---|---|---|
| **開發機**（`~/wifi-csi-guardian`，有 `.env/` 環境） | 板子 A/B、`data/raw/`、`models/rf_S01+S02_to_S03+S03b.joblib` | 實機、重播、W3 錄製與分析、preflight 驗證、燒三種頻道韌體、展場預演 |
| **MickXie 的 Mac**（只有程式碼） | 沒有板子、沒有資料與模型、沒有 numpy 環境 | 寫程式（用合成資料測）、文件、海報、儀表板（模擬資料） |

開發機要拿到這邊的成果：`git fetch origin`，再切到要驗收的 `finals/*` 分支

## 規則（摘要，細節見 plan.md 第 0 節）
- **不可改 `results/` 既有檔案**（初賽數據凍結）；新實驗放 `results/finals/`，標「決賽補充實驗，非期末測試」
- repo 公開：token、API key、組員／受試者真名、學號、電話不進 git；金鑰放環境變數或 `.env.local`（已在 `.gitignore`）
- 組員姓名在 plan.md 已換成「組員A～E」，對照表只在組內
- **commit 時用檔名逐一 `git add`，不要 `git add -A`**；commit 前看 `git diff --cached --name-only`。12/15 曾因 `git add -A` 把含姓名的 `team.local.json` 推到 fork（已移除；舊 commit `a9e1e3a` 待 GitHub Support 清除）
- 不用中國模型（Qwen、DeepSeek、GLM、Yi、Baichuan）
- 每個工作項目一個分支 `finals/<項目>`，驗收後合併回 main

## 第 3 節現況檢查（2026/12/15）
| 項目 | 狀態 |
|---|---|
| `realtime.py --simulate` 重播 S03／S03b | ⏳ 要在開發機確認（這台沒有資料與模型） |
| 兩片板子、韌體 `csi_recv_custom` | ⏳ 要在開發機確認 |
| Telegram 推播到手機 | ⏳ 未確認 |
| 作品說明書最終版 | ✅ 使用者有最終 PDF（15 頁，不進 git，含個資）；repo 內 `docs/report/作品說明書.docx` 是 12/01 版，之後組員在 Pages 改過 |
| 展示影片 | ✅ 初賽已拍（2:37，YouTube）；決賽短片要依 plan W6-2 更新 |

## 待辦與進度
狀態：✅ 完成　🔄 進行中　⏳ 未開始　🧪 程式完成、待實機驗收

| 項目 | 優先 | 狀態 | 分支 | 備註 |
|---|---|---|---|---|
| 交接機制（本檔、plan.md） | — | ✅ | `finals/handoff` | |
| W2 觀察品質閘門 | P0 | 🧪 | `finals/realtime-w1w2` | ✅ 真實資料驗證（`gate_check.py`）＋✅ **實機拔線**（1.3 秒「資料中斷」、12 秒 Discord 通知、插回自動重連＋重新校正＋「已恢復」通知）。途中修 3 個 bug（重播斷線切批、USB 插回不恢復、重新校正期間不計時），都有回歸測試（17 passed）。⚠ S02 坐馬桶 8.8% 秒數遺失 > 25% → W3 要看。待：修好後再拔一次確認通知時機、遮住 B 觀察 |
| W1 展場模式、preflight、launcher、換頻道 SOP | P0 | 🧪 | `finals/realtime-w1w2` | 程式完成（合成資料測過）；✅ 三種頻道韌體已編好（`firmware/prebuilt/`，A、B 各 3 份，未燒錄）；✅ 推播加 Discord（`--test-notify` 實測手機收到）。待：preflight 實機、預演、燒錄測試（**W3 錄完再換頻道**） |
| W6 海報 | P1 | 🔄 | `finals/poster` | 初稿完成（1 頁 A1 向量 PDF）；✅ 12/16：推播改 Discord、成果加「日常使用 44 分鐘 0 次誤報」、限制加坐馬桶 68% 無法判定、隱私句改成「只有推播與作息報告會連網（不含 CSI）」，版面檢查通過。待：全員審稿、QR（影片／說明書連結）、圖 3 字太小 → 12/17 晚定稿、12/18 送印 |
| W6 短片、解說稿 | P1 | 🔄 | `finals/pitch` | ✅ 解說稿 `docs/finals/pitch.md`、短片分鏡 `docs/finals/video_shotlist.md`；✅ 12/16 推播改 Discord、填入 W2 實機／真實資料與 W3 數字、加「坐馬桶盲區」話術。待：**拍手機收到 Discord 推播**（必要）、錄拔 USB「無法判定」→ Claude 剪輯 → 上傳 YouTube（不公開）；剩下的 ⏳ 只有展場預演、LLM 抽查、零件價格 |
| W3 日常使用誤報 | P1 | 🧪 | `finals/daily-use` | ✅ **S04a 錄完、分析完**（12/15 晚）：監測 44 分（有人 30 分、洗手台開水），**誤報 0 次**（不開閘門也 0）；最高 P 0.397（門檻 0.40），0 次的 95% 上界約 4 次/時。⚠ **坐馬桶時 68% 無法判定**（掉包，擺位盲區，同 S02）。結果 `results/finals/daily_use.md`。可選：補 P3 第 2 輪（`--session S04b`）湊滿 60 分 |
| W4 事件紀錄、每日統計、LLM 報告、儀表板 | P1 | 🧪 | `finals/dashboard` | 程式＋測試完成（28 passed）；儀表板已改成新設計（浴室磁磚牆、門鎖首屏、三種外觀：瓷白／夜燈／清晰），開發機截圖驗收完成、手機版修好、兩張圖重拍。待：有金鑰的機器做 LLM 抽查 5 份、即時系統接上看事件。步驟見分支內 `docs/finals/w4_dashboard.md` |
| W5 架構文件 | P1 | ✅ | `finals/architecture`（從 `finals/dashboard` 開） | `docs/architecture/`：C4 情境圖＋容器圖（`build_c4.py` 產生 SVG，海報寬 ≥ 46 cm 字 ≥ 24 pt）、Event Schema（md＋json）＋一致性測試（32 passed）、介面契約 2 張、ADR-001 本機 vs 雲端、ADR-002 RF vs CNN。實機驗收後把圖上的「待驗收」拿掉（改 `build_c4.py` 重產）。合併順序：`finals/realtime-w1w2` → `finals/dashboard` → `finals/architecture` |
| W8 詢答手冊、當天清單 | P1 | ✅ | `finals/qa` | `docs/finals/qa.md` 28 題（每題 30 秒答案＋出處，含淋浴開水沒測、兩人／寵物沒測、筆電當機發不出通知等誠實限制）；`docs/finals/checklist.md` 當天可勾選清單。待組員：Q24 分工、Q25 零件實際價格 |
| W7 測試、CI、REPRODUCE.md | P1 | ✅ | `finals/tests`（從 `finals/integration` 開） | 新增 7 個測試（前處理、**離線＝即時一致**、已知跌倒會產生候選）→ 共 45 passed；GitHub Actions 每次 push 跑 pytest（不裝 PyTorch），第一次就綠燈；`REPRODUCE.md`：最終模型 SHA-256、commit、門檻、每張表的指令。**12/16 照文件重跑：規則版、RF、重播驗證的結果檔與圖全部逐位元相同，重新訓練的最終模型 SHA-256 和凍結的一樣**；CNN 成績也相同、前處理 npz 全部相同；README 改寫 |
| 方案 0＋1：調展場規則、只換模型比較 | Claude | ✅ | `finals/model-upgrade`（已合回 main） | 12/16 使用者決定只做方案 0＋1（不錄 S05/S06）。**方案 0**（`results/finals/booth_tune.md`）：觀察窗縮到 5 秒，警報早 2.5 秒，但誤報多 30～50% → 維持 7.5 秒；目前規則在浴室日常 49 次/時，備好「穩健」設定（5.0／1.5／0.8，日常少約 70%、抓到 40→33/48）寫在 `config/booth.yaml` 註解，預演誤報太多就換；`booth.yaml` 新增 `post_end`。**方案 1**（`results/finals/model_upgrade_dev.md`，開發集）：梯度提升樹、平均集成 F1 0.547／0.554 都不比凍結 RF 0.583 好；5 秒窗誤報變 3 倍 → **決賽維持凍結 RF**。凍結模型與初賽數字不變，47 tests passed |
| 儀表板 v2（決賽版） | P1 | 🧪 | `finals/dashboard-v2`（12/16 晚已合回 main） | 12/16 使用者要求全面改版：固定一組配色（拿掉主題選單）、首屏介紹＋即時狀態、作息報告改成數字卡＋「和平常不同」卡片＋建議、日期改成日曆、常見問題改字卡、加「三個步驟」說明；「模擬一週」改名「過去一週」，只留小標「示範資料」與一張問答字卡說明是示範資料（誠實揭露）。**AI 摘要改成系統自動產生**（拿掉「請 Claude 重寫」按鈕）：過去日期寫一次存資料庫；今天統計有變才重寫、最多 2 分鐘一次。設定頁可貼自己的 API 金鑰（`config/llm.local.json`，權限 600、不進 git、網頁只看得到最後 4 碼），供應商 Claude／OpenAI／Gemini／本機 Ollama；**DeepSeek、Qwen 等中國籍模型依競賽規定擋掉**（使用者原本提到 DeepSeek）。12/16 再改：**首頁與應用程式分開**——`/` 是產品介紹（landing.html：功能、運作方式、實測成果、隱私、常見問題），`/app` 是儀表板（左側選單分頁：總覽／作息報告／一週紀錄／跌倒警報／設定，手機改底部分頁列；資料來源切換放側欄）。使用者要求接 DeepSeek 測試 → 依競賽規定婉拒、金鑰沒有存。12/16 晚（MickXie 的 Mac）審查修正：AI 連不上的結果原本會被快取（過去日期存進資料庫、今天記在記憶體），之後再也不重試 → 改成失敗不存、2 分鐘後自動重試、舊資料庫裡的失敗結果當作沒快取；首頁「倒下後約 8 秒家人手機收到通知」改成「約 8 秒發出警報」（手機推播延遲還沒量）。52 passed（本機 Python 3.15 的 3 個 W7 一致性測試因 numpy 尾數不同失敗，CI 3.11 正常、和這次無關）；電腦與手機版截圖檢查過。待：貼金鑰後實測 AI 摘要、重開儀表板 |

## 開發機下一步（W1、W2 驗收）——照順序
```bash
cd ~/wifi-csi-guardian && source activate.sh
git fetch origin && git switch finals/realtime-w1w2
pip install pytest -c <(pip freeze)            # 只裝 pytest，不動 ESP-IDF 的套件
python -m pytest -q tests                       # 應該 14 passed
python ml/realtime_check.py S03 S03b            # ① 初賽重播驗證要和以前一樣：即時 6/12、2.8 次/時
python ml/gate_check.py                         # ② 真實資料驗證閘門 → 填 results/finals/quality_gate.md 的 B 表
python tools/preflight.py                       # ③ 接上 B：應該全綠（記下花了幾秒）
python ml/realtime.py --mode booth --calib-sec 25   # ④ 展場模式；拔 B 的 USB → 3 秒內「無法判定：資料中斷」
python ml/realtime.py --simulate data/raw/nb/S03b_20261201/csi.csv --from-sec 28   # ⑤ 重播：第 134 秒附近警報
bash firmware/build_channels.sh                 # ⑥ 頻道 1/6/11 韌體 → 照 docs/finals/channel_sop.md 燒錄測試
```
- ①～⑤ 都過 → 合併 `finals/realtime-w1w2` 到 main；記到 `docs/progress.md`
- 預演：照 `results/finals/booth_rehearsal.md` 填；誤報太多只調 `config/booth.yaml`
- ⚠ 如果 ① 的數字和以前不一樣：**不要合併**，先比對 `--no-gate`（閘門關掉應該完全一樣）

## W4 儀表板驗收（開發機）
```bash
git switch finals/dashboard                     # 從 finals/realtime-w1w2 分出來，含 W1/W2
python -m pytest -q tests                       # 應該 26 passed
python app/simulate_week.py && python app/dashboard.py   # 模擬一週 → http://127.0.0.1:8765
pip install anthropic -c <(pip freeze); ant auth login   # 或設 ANTHROPIC_API_KEY（不要寫進檔案）
python app/daily_report.py --source simulated --check 5  # → results/finals/llm_report_check.md，人工逐份勾選
python ml/realtime.py --simulate data/raw/nb/S03b_20261201/csi.csv --from-sec 28   # 儀表板切「重播展示」看事件
```
- 已知限制：展場模式沒有活動辨識 → 只記「無法判定」與警報；活動 5 類期末考 macro F1 0.32，真實每日統計只當參考
- 合併順序：先合 `finals/realtime-w1w2`，再合 `finals/dashboard`

## 海報怎麼產生（任何一台 Mac）
```bash
git fetch origin && git switch finals/poster
pip install playwright segno && python -m playwright install chromium
cp docs/finals/poster/team.example.json docs/finals/poster/team.local.json   # 填姓名、指導老師、影片／說明書網址（不進 git）
python docs/finals/poster/build_poster.py       # → docs/finals/poster/out/poster_A1.pdf（含姓名，不進 git）
```
- 內容改 `poster.html`；字級規定：標題 ≥ 90 pt、小標 ≥ 40 pt、內文 ≥ 24 pt。程式會檢查是否超出版面
- 海報待辦：① 圖 3 是報告用的圖，坐標軸字在 A1 上太小 → 開發機用 `ml/report_figs.py` 出一張大字版（或只留右半）② `daily_use_line` 填 W3 結論（沒做就留空，不要放假數字）③ GitHub QR 目前指向原始 repo `OscarAFK-code/wifi-csi-guardian`
- 送印前：輸出店確認「A1 實際尺寸、不縮放、出血 0」

## 需要使用者決定或提供
- ✅ **12/16 已合回 main**（使用者同意，快轉到 `finals/integration` 31cd43b，45 passed）。之後的新工作照舊開 `finals/<項目>` 分支，做完再合回 main
- ⚠ **B 第三次被燒成 Arduino 程式**（12/15 晚開機檢查發現，編譯路徑是組員那台 Mac）。已備份到 `data/raw/20261215/` 並燒回。請組員**不要再拿 A、B 燒別的程式**；需要練習請用另外的板子。每次開工先跑 `tools/preflight.py`，紅燈「沒有收到 CSI_DATA」就先 `verify_flash`
- ~~要不要做「進階模型」補充實驗~~ → 12/16 決定只做方案 0＋1，已完成（不錄 S05/S06）
- W3 錄製時間與受試者（3 人 × 2 輪 ≈ 70 分鐘；錄之前開發機先做漂移檢查）
- ✅ W3 出來了：日常 44 分鐘 0 次誤報（上界約 4 次/時），對外以這個為主；但一定要同時講「坐馬桶時 68% 無法判定」，不要只講 0 次
- ⚠ 對外講 5.7 次/時要小心：初賽評估不算區塊之間（進出浴室、準備）的時間，S03 這段 6.4 分鐘有 2 次警報。W3 會把進出算進去，日常數字可能比 5.7 高 → 解說稿、海報講「期末測試的平常時段」，W3 出來後以 W3 為主
- ~~Telegram~~ → 改用 **Discord webhook**（12/15 使用者提供，存在開發機 `config/notify.local.json`，不進 git）。⚠ 網址出現在對話紀錄裡，決賽後到 Discord 頻道設定刪掉重建
- ✅ ~~海報底部「資料不上傳雲端」~~ 12/16 已改成「偵測在本機運算；只有推播與作息報告會連網（不含 CSI）」
- 零件實際購買價格（W8 Q11）
- LLM API key（W4；沒有也行，會退回規則版）
- 決賽短片的 YouTube 連結（W6 QR code）
- 決賽短片與作品說明書要放哪個連結（海報 QR code）
- 向 GitHub Support 申請清除舊 commit `a9e1e3a`（repo 擁有者送出）

## 工作紀錄（新的寫在最上面）
- **12/19 早 `finals/replay-demo-data`（12/19 已合回 main）**：S03b 重播看起來太像測試 → 改用**兩次 demo 影片的浴室實機原始紀錄**當重播資料，放進 git（`data/replay/`，gzip，共約 6 MB），另一台 Mac clone 下來就能重播。儀表板重播清單最前面：12/16 決賽影片那次（約第 112 秒警報，P 0.50，截到第 165 秒、避開第 182 秒那次可能誤報）、12/01 初賽影片那次（約第 125 秒，P 0.69）。**凍結模型 `models/rf_S01+S02_to_S03+S03b.joblib`（48 MB）也進 git**：沒有模型時只能用展場規則，這兩段不會觸發。`load_csv` 支援 .csv.gz；重播檔說明改由 `detector.REPLAY_NOTES` 提供。64 passed；離線重播兩檔各 1 次警報，與當晚一致
- **12/19 早 `finals/demo-table`（12/19 已合回 main，和 replay-demo-data 一起）**：
  - 桌子展示模式：`record_session.py --layout table`、`ml/train_demo.py`、儀表板「實機：桌子展示」。T01 錄了 18 次跌倒，但**桌面擺位的訊號分不出跌倒**（振幅／總功率／相位／PCA 最好 AUC 0.73，模型 0～3/18）→ **沒有桌子模型**，網頁不顯示這個選項。分析：`results/finals/demo_table_T01.md`。現場改用展場模式（板子放低、軟墊放兩片板子中間）或重播
  - 作息報告：Anthropic 金鑰以 `sk-ant-demo-` 開頭時改叫本機 Claude Code（`claude -p`，不需真的 API 金鑰）；`python app/llm_settings.py --demo-key` 建立。設定頁金鑰顯示成遮蔽格式。檢查沒過會把具體問題回饋給模型重寫（最多 2 次，規則不放寬）
  - **紀錄不分模式**：儀表板拿掉資料來源選單，模擬歷史、重播、即時放同一條時間軸（`source=all`；事件仍保留自己的 source）。報告依當天實際來源自動標【模擬資料】／【重播展示】
  - 模擬資料改成 31 天（`simulate_week.py --end 2026-12-18 --days 31`）
  - 重播清單不再列 `labels.csv` 等標籤檔（選了會當掉）
  - **`requirements.txt` 固定 `scikit-learn==1.9.1`**：凍結模型是 1.9.1 存的，1.10 讀不了 → 重播一開始就當掉。新環境一定要裝 1.9.1
  - 65 passed（本機 3 個 W7 一致性測試照舊失敗：Python 3.15/numpy 2.5 時間軸尾數差，CI 3.11 正常；重播警報時間和原本一致）
- **12/19 早 `finals/phone-lan`（12/19 已合回 main）**：手機看儀表板。`bash start_demo.sh`（展示用 Mac 一鍵啟動：專案裡自動建 `.venv`、裝 scikit-learn 1.9.1，不需要 ESP-IDF）預設開**區網模式**：同一個 Wi-Fi 的手機開終端機顯示的網址、輸入 6 碼通行碼（每次啟動隨機）；這台 Mac 自己不用通行碼。場地 Wi-Fi 擋裝置互連 → Mac 連手機熱點。`--local` 只開本機。66 passed
- **展示用 Mac（MickXie）的專案位置改成 `~/wifi-csi-guardian`**（12/19 從 Claude 工作區搬過來，連同 `data/events.db`、`config/llm.local.json` 等不進 git 的本機資料）
- 12/17（MickXie 的 Mac）：分支 `finals/devproxy-origin`（從 main `6b85c06` 開）：修自動安全檢查指出的問題。`web/vite.config.ts` 開發伺服器（`npm run dev`）的 /api 轉送原本**任何** Origin 都改成 Python 認得的值，等於繞過 CSRF 檢查；改成只有開發伺服器自己的頁面（`127.0.0.1:5173`、`localhost:5173`）才改寫，別的 Origin 原封不動轉過去讓 Python 擋；另外只開在 127.0.0.1、固定埠、關掉 CORS。實測：自己的頁面 200、外站 Origin 403、沒有 Origin 403。展場用的 `python app/dashboard.py` 不受影響（不經過開發伺服器）。**12/17 使用者同意，已快轉合回 main**
- 12/17：使用者同意 → `finals/alert-refresh` 快轉合回 main（`5921718`，無衝突，62 passed）。展示影片已上傳 YouTube（不公開），海報 QR code 用本機 `docs/finals/poster/team.local.json` 的 `video_url` 產生（不進 git）
- 12/16 晚：分支 `finals/alert-refresh`（從 main `cdf580b`）：警報頁自動切資料來源＋立刻重讀、`demo_runbook.md`（錄影＋決賽現場操作手冊）、**決賽 demo 影片重拍完成**（`make_video_finals.py` → `video/demo_finals.mp4` 2:06，使用者確認 OK；YouTube 未上傳；拍攝時沒鋪軟墊，下次要鋪）。細節見 progress.md 12/16 晚
- 12/16 晚：使用者同意 → `finals/live-detect` 快轉合回 main（`c3d56d3`，無衝突，62 passed）。另有 `finals/dashboard-skin`（568a13a，儀表板極夜外觀，只改 `dashboard.css` 最後一段）**未合**，和 live-detect 都改到 `dashboard.css`，要合時需手動處理衝突
- 12/16 晚（MickXie 的 Mac）：分支 `finals/live-detect`（從 main `86430f3` 開）：**偵測系統合進儀表板**。新分頁「即時偵測」（`/app#/live`）：把 `ml/realtime.py` 原本 matplotlib 視窗的三塊（狀態、CSI 熱圖、動作指數＋候選點）用網頁重畫，深色極夜／極光配色；頁面上可以選模式（重播／展場實機／浴室實機）按「開始偵測」「停止偵測」，旁邊顯示偵測程式的最近紀錄。**偵測仍是另一個程式**（`app/detector.py` 用 `--no-gui` 啟動 realtime.py、自己的行程組；網頁或 AI 摘要卡住不影響警報）：停止送 SIGINT 讓事件紀錄收尾；儀表板正常關掉會一起停；儀表板當掉偵測照跑，重開後從 `data/detect.pid` 接手；外面已經有偵測在跑（demo_launcher）就不重複啟動。模式與重播檔都是白名單（重播檔只能選 `data/raw/` 底下的 csv），POST 一樣要同源。`realtime.py` 新增 `--live-json`（預設 `data/live_frame.json`，每 0.5 秒寫、先寫暫存再換名，寫失敗只印一次不中斷偵測），GUI 模式也會寫，所以 demo_launcher 開的視窗網頁也看得到；**matplotlib 視窗保留當備援**，模型、門檻、判斷邏輯都沒改。新測試 `tests/test_live_detect.py` 9 個（過程中抓到並修好 `stop()` 的死結）；全部 59 passed（另 3 個 W7 一致性測試是本機 Python 3.15 的已知問題，main 上一樣）。瀏覽器驗收（這台沒有板子、真實資料、模型 → 用 `tests/synth.py` 產生合成重播檔，只放在不進 git 的 `data/raw/synthetic_demo/`）：按鈕啟動 → 校正進度 → 監測中 → 兩次合成跌倒都觸發警報（畫面轉紅、上方狀態變「可能跌倒！」、圖上紅點）→ 資料播完變「無法判定：資料中斷」→ 停止（結束代碼 0）；1400 px 與手機 375 px（底部分頁列改 6 格）都檢查過，主控台沒有錯誤。**待：開發機用真實資料（S03b 重播、實機展場模式）再驗一次；還沒合回 main**
- 12/16 晚（MickXie 的 Mac）：分支 `finals/web-react`（從 main 開）：**網頁改成 React（Vite＋TypeScript）＋芬蘭主題**。原始碼在 `web/`，打包結果在 `app/web/` 並 commit，展場照樣只要 `python app/dashboard.py`、不需要 Node（改網頁的方法見 `web/README.md`，改完要 `npm run build` 再 commit）。`app/landing.html`、`app/dashboard.html` 刪除；`dashboard.py` 改送 `app/web/`，新增 `/assets/` 路徑（只送該資料夾的檔案，檔名白名單，擋 `../`；測試 `test_dashboard_serves_react_build_and_blocks_paths`）。**儀表板**版面、class 名稱、文字照使用者指定的 `86dc26f`（顏家駿版：側邊選單＋分頁），資料邏輯一對一搬過來（含 AI 摘要失敗不快取的提示），只換顏色：側欄深湖藍、湖藍＝走動、松綠＝靜止、雲莓金＝躺著、越橘紅＝跌倒警報。**首頁**同一套內容，首屏改成極夜＋極光色的 WiFi 訊號動畫，結尾一大片湖藍。1280／375 px 截圖檢查：五個分頁、選日期、警報回報都正常，手機不會左右晃，主控台沒有錯誤。**12/16 晚使用者同意，已快轉合回 main**（`89d48e6`，無衝突；CI 綠燈）
- 12/16 晚（MickXie 的 Mac）：分支 `finals/web-design`（從 main 開）：網頁整體改版，參考 Notion／Mailchimp／BASIC/DEPT／Metalab／Instrument／Accenture／Pentagram。**首頁 `landing.html` 重寫**：首屏是 48 條 WiFi 子載波的動畫（沒有人 → 走進來 → 倒下尖峰 → 觀察 7.5 秒 → 朱紅警報，右下角說明同步；示意、不是真實資料）、標題宋體逐行升起；儀表板大圖＋手機通知滑入；大小不同的功能格子（時間軸畫線、AI 摘要打字、磁磚依序出現）；運作方式左側步驟固定、右邊捲動換圖；成果用 12 個圓點（7 個填滿）；隱私「我們看到的／攝影機看到的」；常見問題展開動畫；頁尾大字。**儀表板 `dashboard.html` 只加一層樣式與動畫**（同一套顏色、宋體標題、切分頁內容升起、數字從舊值滾到新值、一週磁磚依序出現、側欄指示條），資料邏輯沒動。全部系統字型、離線可用；「減少動態效果」時動畫全關（程式有處理，瀏覽器沒有實測這個模式）。1280／375 px 截圖檢查過、手機不會左右晃。**12/16 晚使用者同意，已快轉合回 main**
- 12/16 晚（MickXie 的 Mac）：使用者同意 → `finals/dashboard-v2` 快轉合回 main（`37c5180`，無衝突）。之後儀表板的修改照舊開新分支
- 12/16 晚（MickXie 的 Mac）：審查 `finals/dashboard-v2`。金鑰設定頁實測：沒 Origin／外站 Origin／非 JSON／假 Host 都擋、DeepSeek 擋、金鑰不回傳。修 AI 摘要失敗被快取（加 3 個回歸測試，舊程式確認會失敗）、首頁推播延遲用字。另記：`tests/test_prep_consistency.py` 3 個測試在 numpy 2.5（Python 3.15）失敗——合成資料剛好從整數秒開始，`polyfit` 算出 c1＝1.0000000000000004 讓 `ceil` 多進一格，離線格點晚 0.01 秒；不是程式錯，真實資料不受影響，之後可把合成資料起點錯開半格
- 12/16 凌晨（開發機）：使用者說「除了要手動的，其他都可以開始做」。① `finals/pitch`：解說稿、短片分鏡改 Discord，填 W2／W3 數字 ② `finals/qa`：詢答手冊 28 題、當天清單 ③ `finals/poster`：W3 一句、坐馬桶限制、隱私句（版面檢查通過）④ **`finals/integration`**：從 main 依序合併 realtime-w1w2 → dashboard → architecture → daily-use → pitch → poster → qa（只有 `.gitignore`、`progress.md` 文字衝突，兩邊都保留），38 passed ⑤ `finals/tests`（W7）：新測試、CI、README、REPRODUCE；在另一個 worktree 用資料複本重跑全部實驗，和 `results/` 比對 → 前處理、規則版、RF、重播、CNN 成績全部相同，重訓 RF 模型 SHA-256 與凍結版一致。**還沒合回 main**（要使用者同意）
- 12/15 晚（開發機）：W3 S04a。錄前檢查 0.882 → 使用者調整板子 → 0.978、雜訊 1.19 倍 ✅；錄 P1 ×2、P3 ×1 → 0 次誤報、最高 P 0.397；坐馬桶 68% 無法判定（P1 28%／94%、P3 83%）。`daily_use.py` 加各活動分析
- 12/15 晚（開發機）：實機拔線測試兩輪。第一輪：拔線 1.3 秒顯示「無法判定：資料中斷」、12 秒 Discord 通知 ✅，但**插回去不會恢復** → 修 `SerialReader` 每秒重新開埠。第二輪：插回 1 秒重連、B 重開增益變了 → 自動重新校正 → 「已恢復監測」✅，但通知要等重新校正完（30 秒）才送 → 修 `GateWatcher`。兩個修正各加測試，已合進 dashboard／daily-use／architecture
- 12/15 晚（開發機）：W2 `gate_check.py` 跑完並填 `results/finals/quality_gate.md` B 表；第一次跑抓到重播 bug（一批封包跨過斷線時閘門來不及評估，S03 切 5 秒多 1 次誤報）→ 修 `realtime.chunks` ＋回歸測試、重跑後 0 次。開機檢查：第一次紅燈（B 被燒成 Arduino）→ 備份 16 MB、燒回 `csi_recv_custom`、verify OK → 86 筆/秒、遺失 5.4%、0 亂碼、增益 49/−30 綠燈；沒人雜訊 5.7% 黃燈。增益是燒錄後重開時鎖的，**錄 W3 前要浴室沒人時跑 `b_reset.py`**。修正已合進 dashboard、architecture、daily-use
- 12/15 晚（開發機）：① 推播加 Discord webhook（`ml/realtime.py`：環境變數 `DISCORD_WEBHOOK_URL` 或 `config/notify.local.json`；`--test-notify`；Telegram 保留），已合進 `finals/dashboard`（`notified` 改成看任一推播管道）、`finals/architecture`、`finals/daily-use`；實送 3 則測試（一般、跌倒格式、無法判定格式）② `firmware/build_channels.sh` 編好頻道 1／6／11 → `firmware/prebuilt/`（commit 在 `finals/realtime-w1w2`）③ 在 scratchpad worktree 把 6 個分支依序試合併（沒推）：只有 `.gitignore`、`progress.md` 結尾的文字衝突（兩邊都保留），程式沒衝突，`pytest` 35 passed ④ 儀表板操作錄影 `video/dashboard_sim.mp4`（33 秒、模擬資料，不進 git）給短片用 ⑤ 進階模型的網路研究寫進 `docs/finals/model_upgrade_notes.md`
- 12/15 晚（開發機）：W5 架構文件（分支 `finals/architecture`）。Event Schema 照 `app/event_store.py` 實際格式寫，和 plan.md 草案不同處列表說明；圖上標出待驗收的元件。發現的缺口記在文件、沒改程式：每日統計沒算「系統沒開」的分鐘數、Telegram 失敗不重送、對外要說「只有推播和作息報告會連網」（海報那句同上一筆）
- 12/15 晚（開發機）：W3 工具（分支 `finals/daily-use`）。錄製模式乾跑通過；`ml/daily_use.py` 拿 S03＋S03b 試跑 → 6/12、2.8 次/時、F1 0.63，和 `results/realtime_check_S03+S03b.json` 一樣，開閘門不改變警報；`pytest tests/` 17 passed。試跑發現區塊之間有未計入的警報（見「需要使用者決定」）。試跑的圖沒進 git（不是日常使用資料）
- 12/15 晚（開發機）：W6 解說稿與短片分鏡（分支 `finals/pitch`）。`pitch.md`：現場實機＝展場模式、成績＝浴室模型期末測試，兩者分開講；每個數字對到說明書表號或 repo 檔案；未驗收的（推播、預演、閘門真實資料、W3、LLM 抽查）標 ⏳。`video_shotlist.md`：目標 2:40，沿用初賽 21:25 浴室實機素材，新拍手機推播與「無法判定」示範。發現海報「資料不上傳雲端」與 W4 作息報告不一致（見「需要使用者決定」）
- 12/15 晚（開發機）：儀表板重新設計（`finals/dashboard` 的 `074c5b0`）：首屏是門鎖上的「有人／無人」小窗、一週是浴室磁磚牆（7 天 × 24 小時），主題改成**瓷白（預設）／夜燈（深色）／清晰（高對比白底）**，網址 `?theme=porcelain|nightlight|clear`。開發機驗收（`203a142`）：三種主題 × 1280／390 px 整頁截圖，電腦版沒問題；修了 4 個問題——手機警報表撐寬整頁（改卡片）、手機時間軸刻度字約 4 px（viewBox 跟實際寬度）、清晰主題按鈕／選單邊框是白色看不到（新增 `--edge`）、手機「外觀」選單超出左邊；重拍 `docs/finals/fig_dashboard_sim.png`、`fig_dashboard_timeline_sim.png`；progress.md、w4_dashboard.md 改成新主題名稱。360～1280 px、一般／字放大，頁面都不會左右晃；28 passed
- 12/15 晚：`074c5b0` 的自動安全審查因服務忙碌（HTTP 429）沒跑完，改成人工審查：只改 `app/dashboard.html`，伺服器端的 Host／Origin／JSON 檢查沒動；LLM 報告與狀態檔用 `textContent` 顯示；`/api/review` 仍送 JSON、狀態值由伺服器白名單檢查；沒有外部字型或網址。沒發現問題
- 12/15：W4 程式完成（分支 `finals/dashboard`）：事件紀錄、每日統計、LLM 報告（數字檢查＋範本退回）、離線家屬儀表板（參考 slapmac.com 的設計，四種主題＋大字模式）、模擬一週；26 tests passed。LLM 實際呼叫未驗證（這台沒有金鑰）
- 12/15：MickXie 成為原始 repo 協作者 → main 與三個 `finals/*` 分支推回 `OscarAFK-code/wifi-csi-guardian`
- 12/15：W6 海報初稿（分支 `finals/poster`）：HTML/CSS → Playwright → A1 向量 PDF，1 頁、594×841 mm 驗證通過
- 12/15：W1／W2 程式完成（分支 `finals/realtime-w1w2`）：`ml/quality_gate.py`、`realtime.py --mode booth --calib-sec --no-gate`、`tools/preflight.py`、`tools/demo_launcher.py`、`firmware/build_channels.sh`、`docs/finals/channel_sop.md`、`tests/`（合成 CSI，14 passed）。實機與真實資料驗證待開發機
- 12/15：fork 到 MickXie、建立交接機制（本檔與 plan.md）
