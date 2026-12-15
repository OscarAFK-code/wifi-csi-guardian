# W4 家屬儀表板：怎麼跑、怎麼驗收

> 程式在分支 `finals/dashboard`。全部只在本機執行，資料庫 `data/events.db` 不進 git。

## 1. 先看模擬資料（任何一台電腦，不用板子）
```bash
python app/simulate_week.py            # 14 天模擬作息（結束在昨天）；會先刪掉舊的模擬資料
python app/dashboard.py                # 開 http://127.0.0.1:8765
```
- 右上角「外觀」按鈕：**瓷白**（預設）／**夜燈**（深色，晚上看）／**清晰**（高對比白底，給長輩或列印）、字放大；選了會記在瀏覽器
- 網址加 `?theme=porcelain`、`?theme=nightlight`、`?theme=clear` 可直接指定外觀；`?noanim` 關掉進場動畫（截圖用）
- 手機（≤ 560 px）：警報表改成一筆一張卡片；一週磁磚牆左右滑動（下方有提示）

## 2. LLM 報告抽查（W4 驗收要做）
```bash
pip install anthropic -c <(pip freeze)  # 不動 ESP-IDF 的套件版本
ant auth login                          # 或 export ANTHROPIC_API_KEY=...（不要寫進任何檔案）
python app/daily_report.py --source simulated --check 5
```
- 產生 `results/finals/llm_report_check.md`：5 份報告、用的方法（LLM／範本）、檢查出的問題
- 人工逐份勾選：數字對不對、有沒有多講、語氣適不適合家人看
- 沒有金鑰或沒網路時會自動用規則版範本，展示不會壞

## 3. 接即時系統
```bash
python ml/realtime.py --mode booth --calib-sec 25      # 會寫事件與 data/live_status.json
python app/dashboard.py                                # 切「今日即時」或「重播展示」
```
- 首屏的狀態每 2 秒更新；10 秒沒更新就顯示「即時系統未連線」
- 展場模式沒有活動辨識 → 只會有「無法判定」與跌倒警報

## 4. 誠實規則
- 模擬資料在畫面、報告、圖上都標「模擬」；不要拿模擬數字當成實測
- 報告裡的數字全部由程式算出，LLM 只改寫；任何數字對不上就退回範本
