# 網頁（React）

首頁 `/` 和儀表板 `/app` 的原始碼。資料都由 `app/dashboard.py` 的 `/api/...` 提供。

## 展場：不需要 Node

打包好的檔案在 `app/web/`，已經 commit。展場電腦只要跑：

```
python app/dashboard.py
```

## 改網頁

```
cd web
npm install          # 第一次
npm run dev          # http://localhost:5173（/api 會轉給 127.0.0.1:8765，先另外開 python app/dashboard.py）
npm run build        # 改完一定要跑：輸出到 app/web/，連同原始碼一起 commit
```

## 檔案

- `src/landing/`：首頁。`AuroraSignal.tsx` 是首屏的極光訊號動畫（示意，不是真實資料）
- `src/dashboard/`：儀表板。版面和 class 名稱沿用 `86dc26f`，`dashboard.css` 最後一段是芬蘭主題
- `src/dashboard/live.tsx`：「即時偵測」頁（CSI 熱圖、動作指數、開始／停止偵測）。資料來自 `/api/live`（`ml/realtime.py` 每 0.5 秒寫的 `data/live_frame.json`）與 `/api/detect`（`app/detector.py`）
- `src/shared/theme.css`：顏色。湖藍＝走動、松綠＝靜止、雲莓金＝躺著、越橘紅＝跌倒警報（只用在警報）

全部用系統字型、沒有外部網址，展場沒有網路也能正常顯示；「減少動態效果」時動畫會關掉。
