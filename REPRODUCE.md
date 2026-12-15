# 重現實驗結果（REPRODUCE）

> 目的：讓評審或組員用同一份資料、同一套程式，重跑出作品說明書裡的數字。
> 初賽的結果檔在 `results/`（**凍結，不覆蓋**）；決賽補充實驗在 `results/finals/`。
> 2026/12/16 在開發機上**照這份文件從頭重跑一次**：結果見最後一節。

## 1. 最終模型（凍結）
| 項目 | 值 |
|---|---|
| 模型檔 | `models/rf_S01+S02_to_S03+S03b.joblib`（47,853,157 bytes，不進 git） |
| SHA-256 | `65e3be8be9a440f5aa2a3e1470c228c0568b9e502596b5afd2959960cdc9c5f9` |
| 產生它的 commit | `b8c392c`（2026/12/01 20:10，「期末考 S01+S02 → S03+S03b」）；之後 `ml/` 的訓練與評估程式沒有再改過（`git diff b8c392c -- ml/prep.py ml/dataset.py ml/candidates.py ml/features.py ml/events.py ml/train_rf.py` 是空的） |
| 跌倒模型 | 兩段式：動作指數尖峰 ≥ 校正值 **3.5 倍**當候選 → 33 個候選特徵 → Random Forest（300 棵、`class_weight="balanced_subsample"`、`random_state=0`） |
| 門檻 | P(跌倒) ≥ **0.40**（只用訓練資料內部留一人選出來） |
| 前處理 | 114 個有效子載波（`prep.VALID_SC`）、每封包正規化、100 Hz、因果平滑 10 點；校正 = 開頭沒人那段最安靜的 20 秒 |
| 設定檔 | 浴室模型不讀設定檔（參數都在模型檔和程式裡）。決賽新增的 `config/booth.yaml`（展場模式）、`config/quality_gate.yaml`（品質閘門）不影響初賽數字 |

## 2. 環境
- 開發機：macOS 26.5（Apple Silicon）、Python 3.11.18（`setup_isolated.sh` 建的 `.env/`）
- 套件：numpy 2.4.6、scipy 1.17.1、scikit-learn 1.9.1、joblib 1.6.0、matplotlib 3.11.2、PyTorch 2.15.0（CNN 用 `mps`）
- 只跑自動測試（不需要資料）：`pip install -r requirements-ci.txt && python -m pytest -q tests`（GitHub Actions 每次 push 都跑）

## 3. 資料
- 4 段正式錄製都在同一間浴室（代號 `nb`）、同一個擺位，韌體 `csi_recv_custom`：
  `data/raw/nb/S01_20261201/`、`S02_20261201/`、`S03_20261201/`、`S03b_20261201/`（每個資料夾有 `csi.csv`、`labels.csv`、`labels_aligned.csv`、`meta.json`）
- **原始資料不在 git 裡**（含受試者資料，公開 repo 不放）。需要重現請向團隊索取，放到上面的路徑。
- 前處理（原始 CSV → `data/processed/nb/<session>.npz`）：
  ```bash
  source activate.sh
  python ml/prep.py data/raw/nb/S01_20261201 data/raw/nb/S02_20261201 data/raw/nb/S03_20261201 data/raw/nb/S03b_20261201
  ```
  （`labels_aligned.csv` 是錄完時 `tools/check_session.py` 產生的跌倒尖峰對齊結果，已經在資料夾裡，不用重跑）

## 4. 指令與對應的說明書表格
在專案根目錄執行。每支程式會把結果寫進 `results/`；因為初賽結果已經在 git 裡，**跑完用 `git status` 看有沒有檔案被改**（沒有 = 完全重現；有 = `git diff` 看差在哪，再 `git checkout -- results/` 還原）。
> 說明書的表格編號：以 repo 內 `docs/report/build_report.py` 產生的版本為準；繳交版（12/01 22:47，在 Pages 改過）編號可能不同，下表同時列表名。

| 說明書表格 | 指令 | 結果檔 | 應該得到 |
|---|---|---|---|
| 重播驗證（即時＝離線） | `python ml/realtime_check.py S03 S03b` | `results/realtime_check_S03+S03b.json` | 離線 7/12、5.7 次/時；即時 6/12、2.8 次/時 |
| S01 留一人（開發集） | `python ml/rule_baseline.py --train S01 --loso`<br>`python ml/train_rf.py --train S01 --loso`<br>`python ml/train_cnn.py --train S01 --loso`<br>`python ml/compare.py S01_loso` | `results/{rule_baseline,rf,cnn}/S01_loso.json`、`results/compare_S01_loso.png` | 規則 B 7/18、18.9 次/時、F1 0.41；RF 13/18、9.4 次/時、F1 0.74；CNN 13/18、51.9 次/時、F1 0.39 |
| 跨天測試 | `python ml/rule_baseline.py --train S01 --test S02`（及反方向）<br>`python ml/train_rf.py --train S01 --test S02`（及反方向）<br>`python ml/train_cnn.py --train S01 --test S02`（及反方向）<br>`python ml/compare.py S01_to_S02`、`S02_to_S01` | `results/*/S01_to_S02.json`、`S02_to_S01.json` | RF F1 0.32（S01→S02）、0.49（S02→S01） |
| 期末考（主要成績） | `python ml/rule_baseline.py --train S01 S02 --test S03 S03b`<br>`python ml/train_rf.py --train S01 S02 --test S03 S03b`<br>`python ml/train_cnn.py --train S01 S02 --test S03 S03b`<br>`python ml/compare.py "S01+S02_to_S03+S03b"` | `results/*/S01+S02_to_S03+S03b.json`、`results/compare_S01+S02_to_S03+S03b.png` | **RF 7/12、5.7 次/時、F1 0.67**（清楚 5/7）；規則 B 2/12、F1 0.25；CNN 10/12、90.9 次/時、F1 0.11 |
| 學習曲線 | `python ml/train_rf.py --train S01 --test S03 S03b`<br>`python ml/train_rf.py --train S02 --test S03 S03b` | `results/rf/S01_to_S03+S03b.json`、`S02_to_S03+S03b.json` | 只用 S01 F1 0.63、只用 S02 0.43、合併 0.67 |
| 不同評估方式總整理 | `python ml/multi_session.py S01 S02` | `results/multi/S01+S02.json` | 合併留一人 0.53 |

注意：
- `train_rf.py` 跨 session 時會**覆蓋** `models/rf_*.joblib`。要保留原本的模型就先備份 `models/`（或在另一個資料夾的副本裡跑，見第 5 節）。
- RF 固定 `random_state=0`，重跑結果逐位元相同。CNN 在 `mps` 上訓練，見第 5 節的結果。

## 5. 2026/12/16 重跑結果
做法：在另一個 git worktree（commit `45665b5`，分支 `finals/tests`）跑，`data/processed/` 用複本、`data/raw/` 唯讀、`models/` 用空資料夾（只放一份最終模型的複本給 `realtime_check` 用），不碰開發機原本的 `results/` 和 `models/`。

全部 20 個指令跑完約 13 分鐘（02:12～02:25）。結果：

| 項目 | 結果 |
|---|---|
| 前處理（4 段原始 CSV 重新跑 `prep.py`） | 4 個 npz 的 `t`、`x`、`ok`、`seg`、`meta` **全部相同** |
| 規則版、RF、重播驗證、學習曲線的結果檔（`results/**/*.json`）與圖（`*.png`） | **逐位元相同**（`git status` 沒有任何改動） |
| 重新訓練的最終模型 `rf_S01+S02_to_S03+S03b.joblib` | SHA-256 **和凍結的模型一樣**（`65e3be8b…c9c5f9`） |
| 1D-CNN（`mps`）的結果檔 | 成績全部相同；只有「訓練花幾秒」不同（241 → 234 秒） |
| `results/multi/S01+S02.json` | 成績全部相同；只多一個欄位 `"calib_mi": "quiet"`（12/01 晚加上的設定紀錄，值就是當時用的預設） |
| 圖（`compare_*.png`、各模型的 png） | 全部相同 |

→ 作品說明書的數字可以用 repo 的程式＋原始資料完整重現。
