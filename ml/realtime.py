"""
realtime.py — 即時跌倒偵測（和訓練共用同一套前處理、特徵與模型）
用法：
  python ml/realtime.py                                   # 接 B（1.5 Mbaud）、開視窗，給 demo 用
  python ml/realtime.py --replay data/raw/nb/S03_20261201/csi.csv --no-gui   # 用錄好的檔案重播驗證
流程（比喻：先秤空盤子歸零，再開始秤東西）：
  1. 啟動後前 CAL_SEC 秒是校正：浴室要沒人，挑最安靜的 20 秒當「空浴室」的基準（和訓練時的 dataset.calibration 同一個做法）
  2. 每收到封包：振幅、每封包正規化（prep.amp_norm）→ 依 B 的時鐘內插成 100 Hz → 因果平滑 10 點 → 每 0.1 秒算一次動作指數
  3. 動作指數尖峰 ≥ 校正值 3.5 倍 → 候選；等到尖峰後 7.5 秒，用 candidates.features 算 33 個特徵 → 最終版 RF 判斷
  4. P(跌倒) ≥ 門檻（訓練時選的 0.40）→ 警報：畫面變紅、Mac 語音、（有設定的話）Telegram
  另外每 0.5 秒用活動 RF 顯示目前狀態（參考用，期末考 macro F1 只有 0.32）
推播（可選，兩種都設就兩邊都送）：
  Discord：環境變數 DISCORD_WEBHOOK_URL，或寫在 config/notify.local.json 的 "discord_webhook"（.gitignore 已排除，不會進 git）
  Telegram：環境變數 TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID
  測試推播：python ml/realtime.py --test-notify（送一則「測試」訊息就結束，不用接板子）
  ⚠ webhook 網址就是密碼：不要寫進程式、文件或 git；外流就到 Discord 頻道設定刪掉重建
每次即時執行都會把原始資料存成 data/raw/<日期>/realtime_<時間>.csv（格式和 csi_logger 一樣），之後可以重播

決賽新增（2026/12/15）：
  --mode bathroom（預設）：凍結的最終版 RF（期末考 7/12、5.7 次/時），模型與門檻都不改
  --mode booth：展場模式。大廳和浴室環境完全不同，浴室訓練的 RF 搬不過去，所以改用「現場校正 + 規則」：
                尖峰（相對現場基準）→ 之後 2.5～7.5 秒不動 → 警報。門檻在 config/booth.yaml，只在預演時調
  --calib-sec：校正秒數（預設 60，展場可用 20～30）
  觀察品質閘門（ml/quality_gate.py，W2）：封包太少、遺失太多、資料中斷、環境太吵時顯示「無法判定」並停止發跌倒警報；
                --no-gate 關掉（重現初賽重播驗證時用）
  事件紀錄（app/event_store.py，W4）：每秒把「活動狀態 + 觀察品質」交給 StateTracker，狀態改變才寫進 data/events.db；
                跌倒警報另存一筆 fall_alert；儀表板的狀態燈讀 data/live_status.json。--no-events 關掉
  即時畫面（12/16）：每 0.5 秒把「狀態、CSI 熱圖、動作指數、候選」寫進 data/live_frame.json，
                儀表板「即時偵測」頁照這份畫；儀表板也能用按鈕啟動／停止本程式（以 --no-gui 執行）。
                偵測仍在這個程式裡跑：網頁當掉不影響警報。原本的 matplotlib 視窗保留當備援。--live-json "" 關掉
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime

import numpy as np

import candidates as cands
from dataset import CLASSES, FS, ROOT, Calib
from features import window_features
from prep import amp_norm, load_csv
from quality_gate import DEGRADED, OK, UNAVAILABLE, QualityGate, load_config

sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "app"))
from csi_common import CSIParser  # noqa: E402

MODEL = os.path.join(ROOT, "models", "rf_S01+S02_to_S03+S03b.joblib")
PORT, BAUD = "/dev/cu.usbserial-A5069RR4", 1500000
CAL_SEC = 60.0          # 校正：啟動後收這麼久（浴室沒人），在裡面挑最安靜的 20 秒（和錄製時開頭沒人的區塊一樣長）
CAL_WIN, CAL_STEP = 20.0, 5.0
MI_WIN, MI_HOP = int(0.5 * FS), FS // 10
KEEP = 60 * FS          # 記憶體裡保留最近 60 秒
COOLDOWN = 15.0         # 15 秒內的多次警報只通知一次（和評估的 MERGE 一樣）
GATE_LOOKBACK = 12.0    # 候選的特徵窗（尖峰前 4 秒～後 7.5 秒）+ 判斷延遲；這段時間碰到「無法判定」就不發警報
SYS_NOTIFY_AFTER = 10.0  # 「無法判定」持續這麼久才推播「系統暫時無法監測」（避免一閃就通知家屬）
BOOTH_CONFIG = os.path.join(ROOT, "config", "booth.yaml")
NOTIFY_LOCAL = os.path.join(ROOT, "config", "notify.local.json")   # 本機推播設定（不進 git）
CN = {"empty": "沒人", "active": "活動", "still": "靜止", "fall": "跌倒", "lying": "躺地"}


class Buf:
    """固定大小的時間序列（numpy），附全域索引：row 0 的全域編號是 g0"""

    def __init__(self, width, cap=2 * KEEP):
        self.t = np.empty(cap)
        self.x = np.empty((cap, width), np.float32) if width else np.empty(cap, np.float32)
        self.n, self.g0 = 0, 0

    def add(self, t, x):
        k = len(t)
        if self.n + k > len(self.t):
            drop = self.n + k - KEEP
            self.t[:self.n - drop] = self.t[drop:self.n]
            self.x[:self.n - drop] = self.x[drop:self.n]
            self.n -= drop
            self.g0 += drop
        self.t[self.n:self.n + k] = t
        self.x[self.n:self.n + k] = x
        self.n += k

    @property
    def T(self):
        return self.t[:self.n]

    @property
    def X(self):
        return self.x[:self.n]


class Engine:
    def __init__(self, model, on_alarm=None, log=print, gate=None, cal_sec=CAL_SEC):
        self.m = model
        self.gate, self.gate_now = gate, None     # 品質閘門（可選）；gate_now = 主機時間，由 drain() 設定
        self.cal_sec = float(cal_sec)
        self.suppressed = []                     # 因為品質不足沒發出的警報 (t, p, 原因)
        self.thr = float(model["fall_threshold"])
        self.k = float(model["k_cand"])
        self.n_smooth = int(model["smooth"])
        self.post = tuple(model.get("post", cands.POST))   # 倒下後觀察窗；浴室模型沒有這個欄位 → 預設（凍結）
        self.on_alarm = on_alarm or (lambda *a: None)
        self.log = log
        self.reset("開始")

    def reset(self, why):
        self.seg = getattr(self, "seg", -1) + 1         # 第幾段（B 重開就換下一段）
        self.all_cands = getattr(self, "all_cands", [])  # (段, 時間, P, 警報)：重開也保留，重播驗證用
        self.wrap, self.last_lts, self.gain = 0, None, None
        self.pt, self.px = np.empty(0), np.empty((0, 114), np.float32)   # 還沒用完的原始封包
        self.g_next = None                       # 下一個要內插的格點（單位 1/FS 秒）
        self.tail = np.empty((0, 114), np.float32)   # 最後 n-1 個還沒平滑的格點（因果平滑用）
        self.sm = Buf(114)                       # 平滑後的 100 Hz 訊號
        self.mi = Buf(0)                         # 動作指數（每 0.1 秒）
        self.n_grid = 0                          # 這一段累計的格點數（全域索引）
        self.t_start = None
        self.cal = None
        self.detect_from = None
        self.done_until = -np.inf                # 已經處理過的候選時間
        self.cands = []                          # (t, p, alarm)
        self.state, self.state_p = None, None
        self.last_alarm = -np.inf
        self.next_state_t = None
        if getattr(self, "gate", None) is not None:
            self.gate.reset()
        self.log(f"[重設] {why}：重新校正（要沒人 {self.cal_sec:.0f} 秒）")

    # ---------------- 輸入：一批封包 ----------------
    def feed(self, lts, agc, fft, raw):
        """lts：B 的 local_ts（微秒，有號 32 位元），agc/fft：增益，raw：(n, 256) int8"""
        out = []
        for i in range(len(lts)):
            g = (int(agc[i]), int(fft[i]))
            if self.gain is not None and g != self.gain:
                self._flush(out)
                self.reset(f"增益改變 {self.gain} → {g}（B 重開過）")
            if self.last_lts is not None:
                d = int(lts[i]) - self.last_lts
                if d < -(1 << 31):
                    self.wrap += 1 << 32
                elif d < 0:
                    self._flush(out)
                    self.reset("B 的時鐘往回跳（B 重開過）")
            self.gain = g
            self.last_lts = int(lts[i])
            out.append((int(lts[i]) + self.wrap, i))
        self._flush(out, raw)

    def _flush(self, out, raw=None):
        if not out or raw is None:
            out.clear()
            return
        tb = np.array([o[0] for o in out], np.float64) / 1e6
        x = amp_norm(raw[[o[1] for o in out]])
        out.clear()
        keep = np.r_[True, np.diff(tb) > 0] if len(tb) > 1 else np.ones(len(tb), bool)
        self.pt = np.r_[self.pt, tb[keep]]
        self.px = np.vstack([self.px, x[keep]])
        self._grid()

    # ---------------- 內插成 100 Hz、平滑、動作指數 ----------------
    def _grid(self):
        if len(self.pt) < 2:
            return
        if self.g_next is None:
            self.g_next = int(np.ceil(self.pt[0] * FS))
            self.t_start = self.g_next / FS
        g_last = int(np.floor(self.pt[-1] * FS))
        if g_last < self.g_next:
            return
        tg = np.arange(self.g_next, g_last + 1) / FS
        k = np.clip(np.searchsorted(self.pt, tg), 1, len(self.pt) - 1)
        w = ((tg - self.pt[k - 1]) / (self.pt[k] - self.pt[k - 1]))[:, None].astype(np.float32)
        xg = self.px[k - 1] * (1 - w) + self.px[k] * w
        self.g_next = g_last + 1
        cut = max(0, int(np.searchsorted(self.pt, tg[-1])) - 1)       # 留最後一筆以前的就不用了
        self.pt, self.px = self.pt[cut:], self.px[cut:]
        # 因果平滑（和 prep.causal_smooth 一樣：每點 = 自己和前面共 n 點的平均；最前面不足 n 點就平均現有的）
        n = self.n_smooth
        prev = self.tail
        allx = np.vstack([prev, xg]).astype(np.float64)
        c = np.cumsum(allx, axis=0)
        a = np.arange(len(prev), len(allx))                    # 新格點在 allx 裡的位置；視窗 = (a-n, a]
        lo = a - n
        tot = c[a] - np.where(lo[:, None] >= 0, c[np.maximum(lo, 0)], 0)
        cnt = np.minimum(n, self.n_grid + np.arange(1, len(xg) + 1))[:, None]
        sm = (tot / cnt).astype(np.float32)
        self.tail = allx[-(n - 1):].astype(np.float32) if n > 1 else np.empty((0, 114), np.float32)
        self.sm.add(tg, sm)
        # 動作指數：全域格點 i 滿足 i >= MI_WIN-1 且 (i-(MI_WIN-1)) % MI_HOP == 0（和 prep.motion_index 同一個位置）
        g0 = self.n_grid
        self.n_grid += len(xg)
        first = max(MI_WIN - 1, g0)
        first += (-(first - (MI_WIN - 1))) % MI_HOP
        ts, vs = [], []
        for gi in range(first, self.n_grid, MI_HOP):
            r = gi - self.sm.g0                                # 在 sm 裡的列
            if r - MI_WIN + 1 < 0:
                continue
            ts.append(self.sm.t[r])
            vs.append(self.sm.x[r - MI_WIN + 1:r + 1].std(axis=0).mean())
        if ts:
            self.mi.add(np.array(ts), np.array(vs, np.float32))
        self._step()

    # ---------------- 校正、候選、狀態 ----------------
    def _step(self):
        if not self.mi.n:
            return
        now = self.mi.T[-1]
        if self.cal is None:
            if now - self.t_start >= self.cal_sec:
                self._calibrate()
            return
        self._candidates(now)
        if "window_model" in self.m and now >= self.next_state_t and self.sm.n >= 2 * FS:
            self.next_state_t = now + 0.5
            f = window_features(self.sm.X[-2 * FS:], self.cal.profile)
            p = np.zeros(len(CLASSES))
            wm = self.m["window_model"]
            p[wm.classes_] = wm.predict_proba(np.array([f], np.float32))[0]
            self.state, self.state_p = CLASSES[int(p.argmax())], float(p.max())

    def _calibrate(self):
        tm, mi = self.mi.T, self.mi.X
        best = None
        win = min(CAL_WIN, max(5.0, self.cal_sec - 2.0))      # 校正時間短（展場 20～30 秒）時，挑的視窗跟著縮短
        for a in np.arange(self.t_start + 1.0, tm[-1] - win + 1e-6, CAL_STEP if win >= CAL_WIN else 1.0):
            m = (tm >= a) & (tm < a + win)
            if m.sum() and (best is None or np.median(mi[m]) < best[1]):
                best = (a, float(np.median(mi[m])))
        a = best[0]
        t = self.sm.T
        prof = self.sm.X[(t >= a) & (t < a + win)].mean(axis=0)
        self.cal = Calib(prof, a, a + win, best[1])
        if self.gate is not None:
            self.gate.set_calibration(best[1])
        self.detect_from = tm[-1] - cands.PRE[0]          # 候選至少要有完整的「尖峰前 4 秒」
        self.next_state_t = tm[-1]
        self.log(f"[校正完成] 最安靜 {win:.0f} 秒的動作指數 {best[1]:.3f}｜候選門檻 {self.k} 倍 = {self.k * best[1]:.3f}"
                 f"｜跌倒機率門檻 {self.thr:.2f}")

    def _candidates(self, now):
        tm, mi = self.mi.T, self.mi.X
        if len(tm) < 3:
            return
        pk = cands.find_candidates(tm, mi, self.cal.mi, self.k)
        S = _View(self.sm.T, self.sm.X)
        for i in pk:
            c = tm[i]
            if c <= self.done_until or c < self.detect_from or c + self.post[1] > now:
                continue
            self.done_until = c
            f = cands.features(S, tm, mi, i, self.cal, self.post)
            p = float(self.m["fall_model"].predict_proba(np.array([f], np.float32))[0, 1])
            alarm = p >= self.thr
            if alarm and self.gate is not None and self.gate_now is not None \
                    and self.gate.blocked_since(self.gate_now, GATE_LOOKBACK):
                why = self.gate.shown.text()
                self.suppressed.append((c, p, why))
                self.log(f"   候選 {c - self.t_start:7.1f} 秒｜P(跌倒) {p:.2f}｜品質不足，不發警報（{why}）")
                alarm = False
            self.cands.append((c, p, alarm))
            self.all_cands.append((self.seg, c, p, alarm))
            self.log(f"   候選 {c - self.t_start:7.1f} 秒｜尖峰 {mi[i] / self.cal.mi:5.1f} 倍｜P(跌倒) {p:.2f}"
                     + ("  ⚠ 跌倒警報" if alarm else ""))
            if alarm and c - self.last_alarm >= COOLDOWN:
                self.last_alarm = c
                self.on_alarm(c, p)


class BoothRule:
    """展場模式的「模型」：和 RF 吃同一組 33 個候選特徵（candidates.features，都是 ÷ 現場校正值的倍數），
    但用看得懂的規則判斷：尖峰夠高、倒下後 2.5～7.5 秒夠靜。輸出 P = 符合的條件比例（3 條全中 = 1.0）"""

    DEFAULTS = {"k_cand": 3.5, "smooth": 10, "peak_x_min": 4.0, "post_mean_max": 1.8, "post_frac_lt2_min": 0.7,
                "post_end": 7.5}

    def __init__(self, path=BOOTH_CONFIG):
        cfg = dict(self.DEFAULTS)
        if os.path.exists(path):
            cfg.update({k: v for k, v in load_config(path).items() if k in self.DEFAULTS})
        self.cfg = cfg
        n = cands.NAMES
        self.i_peak, self.i_post, self.i_frac = n.index("peak_x"), n.index("post_mean_x"), n.index("post_frac_lt2")

    def predict_proba(self, X):
        X = np.asarray(X, float)
        c = self.cfg
        ok = np.c_[X[:, self.i_peak] >= c["peak_x_min"], X[:, self.i_post] <= c["post_mean_max"],
                   X[:, self.i_frac] >= c["post_frac_lt2_min"]]
        p = ok.mean(axis=1)
        return np.c_[1 - p, p]

    def as_model(self):
        """包成和 joblib 模型一樣的 dict，Engine 不用改"""
        return {"fall_model": self, "fall_threshold": 0.99, "k_cand": float(self.cfg["k_cand"]),
                "smooth": int(self.cfg["smooth"]), "mode": "booth",
                "post": (cands.POST[0], float(self.cfg["post_end"]))}


class _View:
    """給 candidates.features 用的最小 session：只需要 .t、.x"""

    def __init__(self, t, x):
        self.t, self.x = t, x


# ---------------- 警報輸出 ----------------
class Alerts:
    def __init__(self, voice=True, prefix=""):
        self.prefix = prefix                     # 重播時加「【重播展示】」，不和真實警報混淆
        self.voice = voice and subprocess.run(["which", "say"], capture_output=True).returncode == 0
        self.tg = (os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"))
        self.discord = os.environ.get("DISCORD_WEBHOOK_URL") or local_notify().get("discord_webhook")
        self.last_wall, self.last_text = None, ""

    def channels(self):
        return [n for n, ok in (("Discord", self.discord), ("Telegram", all(self.tg))) if ok]

    def _push(self, msg, wait=False):
        jobs = []
        if self.discord:
            jobs.append(threading.Thread(target=self._discord, args=(msg,), daemon=True))
        if all(self.tg):
            jobs.append(threading.Thread(target=self._telegram, args=(msg,), daemon=True))
        for j in jobs:
            j.start()
        if wait:
            for j in jobs:
                j.join(15)

    def __call__(self, t_event, p):
        self.last_wall = time.time()
        self.last_text = f"{datetime.now():%H:%M:%S} 偵測到跌倒（信心 {p:.0%}）"
        msg = f"{self.prefix}⚠ 浴室偵測到疑似跌倒（{datetime.now():%H:%M:%S}，模型信心 {p:.0%}），請立即確認長輩狀況。"
        print("\n" + "!" * 60 + f"\n{msg}\n" + "!" * 60, flush=True)
        if self.voice:
            subprocess.Popen(["say", "-v", "Meijia", "-r", "190", "偵測到跌倒，請立即確認"])
        self._push(msg)

    def system(self, msg):
        """系統狀態通知（例如「系統暫時無法監測」），不是跌倒警報：不出語音"""
        msg = self.prefix + msg
        print(f"\n[系統通知] {msg}", flush=True)
        self._push(msg)

    def _discord(self, msg):
        """Discord webhook：POST JSON。網址不印出來、不寫進 log（網址本身就是密碼）"""
        try:
            body = json.dumps({"content": msg[:1900], "allowed_mentions": {"parse": []}}).encode()
            req = urllib.request.Request(self.discord, body, {"Content-Type": "application/json",
                                                               "User-Agent": "wifi-csi-guardian/1.0"})
            urllib.request.urlopen(req, timeout=10)
            print("   （Discord 已送出）", flush=True)
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", "")
            print(f"   （Discord 失敗：{type(e).__name__} {code}）", flush=True)

    def _telegram(self, msg):
        try:
            data = urllib.parse.urlencode({"chat_id": self.tg[1], "text": msg}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{self.tg[0]}/sendMessage", data, timeout=10)
            print("   （Telegram 已送出）", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"   （Telegram 失敗：{type(e).__name__}）", flush=True)


def local_notify():
    try:
        with open(NOTIFY_LOCAL, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ---------------- 序列埠 ----------------
class SerialReader(threading.Thread):
    def __init__(self, port, baud, q, save_path):
        super().__init__(daemon=True)
        import serial
        self.port, self.baud = port, baud
        self.ser = serial.Serial(port, baud, timeout=0.2)     # 只開埠、不碰 DTR/RTS → 不會重開 B（增益保持）
        self.q, self.save_path, self.alive = q, save_path, True
        self.n_ok, self.n_reconnect = 0, 0

    def _reconnect(self):
        """USB 被拔掉 → 每秒試著重新開埠，直到插回來（12/15 拔線測試發現：原本讀取執行緒直接結束，插回去也不會恢復）。
        插回去 B 會斷電重開：引擎看到 B 的時鐘往回跳會自動重新校正，閘門在這段期間維持「無法判定」"""
        import serial
        try:
            self.ser.close()
        except Exception:  # noqa: BLE001
            pass
        while self.alive:
            time.sleep(1.0)
            try:
                self.ser = serial.Serial(self.port, self.baud, timeout=0.2)
            except Exception:  # noqa: BLE001
                continue
            self.n_reconnect += 1
            print("\n✅ 序列埠重新連上（B 重開後會自動重新校正，校正時浴室要沒人）", flush=True)
            return True
        return False

    def clock(self):
        return time.time()

    def run(self):
        parser = CSIParser()
        f = open(self.save_path, "w", encoding="utf-8")
        f.write(f"# name=realtime note=realtime.py {datetime.now():%Y-%m-%d %H:%M:%S}\n")
        f.write("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n")
        rows = []
        while self.alive:
            try:
                line = self.ser.readline().decode(errors="ignore")
            except Exception as e:  # noqa: BLE001
                print(f"\n⚠ 序列埠讀取失敗：{e}（等 USB 插回來，每秒重試）", flush=True)
                f.writelines(rows)
                rows.clear()
                f.flush()
                if not self._reconnect():
                    break
                parser = CSIParser()
                continue
            if "gain locked" in line:
                print("\n⚠ B 重新開機、重新鎖增益（需要浴室沒人）", flush=True)
            try:
                info = parser.feed(line)
            except Exception:  # noqa: BLE001  亂碼行不能讓整個讀取執行緒死掉
                self.n_bad = getattr(self, "n_bad", 0) + 1
                continue
            if (not info or info.get("local_timestamp") is None or len(info["raw"]) != 256
                    or info.get("agc_gain") is None or info.get("fft_gain") is None):
                continue
            self.n_ok += 1
            th = time.time()
            self.q.put((info["local_timestamp"], info["agc_gain"], info["fft_gain"], info["raw"], info["id"] or 0, th))
            rows.append(f"{th:.4f},{info['local_timestamp']},{info['id']},{info['rssi']},"
                        f"{info['agc_gain']},{info['fft_gain']},{info['comp_gain']},"
                        f"{' '.join(map(str, info['raw']))}\n")
            if len(rows) >= 200:
                f.writelines(rows)
                rows.clear()
        f.writelines(rows)
        f.close()


class SimReader(threading.Thread):
    """模擬 B：把錄好的 csi.csv 照時間（× speed 倍速）一筆筆送進佇列，測試畫面用"""

    def __init__(self, path, q, speed=1.0, t_from=None):
        super().__init__(daemon=True)
        self.d = load_csv(path)
        self.i0 = int(np.searchsorted(self.d["th"], t_from)) if t_from else 0
        self.q, self.speed, self.alive, self.n_ok = q, speed, True, 0

    def clock(self):
        """模擬的「主機時間」：錄製時的 t_host 照倍速往前走（資料播完、被暫停時也會繼續走 → 能測資料中斷）"""
        if not hasattr(self, "t0w"):
            return float(self.d["th"][self.i0])
        return float(self.d["th"][self.i0]) + (time.time() - self.t0w) * self.speed

    def run(self):
        d = self.d
        t0w = self.t0w = time.time()
        t0 = d["th"][self.i0]
        for i in range(self.i0, len(d["th"])):
            if not self.alive:
                break
            wait = (d["th"][i] - t0) / self.speed - (time.time() - t0w)
            if wait > 0:
                time.sleep(wait)
            self.q.put((int(d["lts"][i]), int(d["agc"][i]), int(d["fft"][i]), d["raw"][i], int(d["ids"][i]),
                        float(d["th"][i])))
            self.n_ok += 1


def drain(q, eng, max_items=5000):
    items = []
    while len(items) < max_items:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            break
    if items:
        lts = [a[0] for a in items]
        gate = eng.gate
        if gate is not None:
            gate.add_packets([a[5] for a in items], [a[4] for a in items])
            eng.gate_now = items[-1][5]
            n0 = eng.mi.g0 + eng.mi.n
        eng.feed(lts, [a[1] for a in items], [a[2] for a in items], np.array([a[3] for a in items], np.int16))
        if gate is not None:
            new = eng.mi.g0 + eng.mi.n - n0
            if 0 < new <= eng.mi.n:
                gate.add_mi(eng.mi.X[-new:])
    return len(items)


class GateWatcher:
    """每 1 秒：評估一次品質；「無法判定」持續 SYS_NOTIFY_AFTER 秒推播一次，恢復時再推播一次；
    有 tracker（app/event_store.StateTracker）時，把這一秒的狀態交給它寫事件紀錄"""

    def __init__(self, eng, reader, alerts=None, tracker=None):
        self.eng, self.reader, self.alerts, self.tracker = eng, reader, alerts, tracker
        self.next_t, self.bad_since, self.notified = None, None, False
        self.q = None

    def tick(self):
        now = self.reader.clock()
        if self.next_t is not None and now < self.next_t:
            return self.q
        self.next_t = now + 1.0
        gate = self.eng.gate
        if gate is not None:
            self._gate(gate, now)
        if self.tracker is not None and self.eng.cal is not None:
            self.tracker.observe(time.time(), self.eng.state, self.eng.state_p,
                                 self.q.as_dict() if self.q is not None else None)
        return self.q

    def _gate(self, gate, now):
        self.q = gate.evaluate(now, calibrated=self.eng.cal is not None)
        # 開機校正不算（還沒開始監測）；但已經在監測時出事（例如拔線 → B 重開 → 重新校正），重新校正那段也要一起算時間，
        # 否則要等重新校正完才通知（12/15 拔線測試第二輪：拔線後 30 秒才通知）
        if self.q.state == UNAVAILABLE and (self.eng.cal is not None or self.bad_since is not None):
            self.bad_since = self.bad_since if self.bad_since is not None else now
            if not self.notified and now - self.bad_since >= SYS_NOTIFY_AFTER and self.alerts:
                self.alerts.system(f"浴室守護系統暫時無法監測（{self.q.text()}），請確認設備或直接聯絡長輩。")
                self.notified = True
        elif self.q.state != UNAVAILABLE:
            if self.notified and self.alerts:
                self.alerts.system("浴室守護系統已恢復監測。")
            self.bad_since, self.notified = None, False


# ---------------- 畫面（demo 用） ----------------
MODE_ZH = {"bathroom": "浴室模式：凍結模型（隨機森林）", "booth": "展場模式：現場校正＋規則",
           "replay": "重播浴室真實資料：凍結模型", "table": "桌子展示模式：現場校正＋桌子擺位模型"}
ONSITE = ("booth", "table")         # 現場校正的模式（展場、桌子展示）：基準叫「現場」，不是「浴室」
TABLE_MODEL = os.path.join(ROOT, "models", "demo_table.joblib")   # ml/train_demo.py 訓練（展示用，非期末成績）
LIVE_PATH = os.path.join(ROOT, "data", "live_frame.json")   # 儀表板「即時偵測」頁讀這份
LIVE_SPAN = 30.0                    # 畫最近幾秒
HEAT_ROWS, HEAT_COLS = 57, 150      # 熱圖縮小：114 個子載波兩兩平均、30 秒每 0.2 秒一格（檔案約 30 KB）


def live_frame(eng, alerts, reader, qa, mode, t0_wall):
    """儀表板要畫的一格畫面。判斷和 run_gui 的畫面一樣：等資料 → 校正中 → 警報／無法判定／品質下降／監測中"""
    fr = {"ts": time.time(), "mode": mode, "mode_zh": MODE_ZH.get(mode, mode), "span": LIVE_SPAN,
          "quality": ({**qa.as_dict(), "text": qa.text(), "reasons": list(qa.reasons)} if qa is not None else None),
          "pkt_per_s": round(reader.n_ok / max(time.time() - t0_wall, 1.0), 1),
          "n_cands": len(eng.cands), "n_alarms": int(sum(a for _, _, a in eng.cands)),
          "state": CN.get(eng.state) if (mode not in ONSITE and eng.state) else None,
          "cal_mi": round(float(eng.cal.mi), 4) if eng.cal is not None else None,
          "k": float(eng.k), "heat": None, "mi": [], "cands": [], "alarm_text": None}
    if not eng.sm.n:
        fr.update(phase="waiting", headline="等待板子 B 的資料…")
        return fr
    now = float(eng.sm.T[-1])
    t0 = now - LIVE_SPAN
    if eng.cal is None:
        left = max(0.0, eng.cal_sec - (now - (eng.t_start or now)))
        where = "現場" if mode in ONSITE else "浴室"
        fr.update(phase="calibrating", cal_left=round(left, 1), cal_total=eng.cal_sec,
                  headline=f"校正中：請保持{where}沒人（{left:.0f} 秒）")
        ref = eng.sm.X.mean(axis=0)
        base = float(np.median(eng.mi.X)) if eng.mi.n else 1.0
    else:
        ref, base = eng.cal.profile, float(eng.cal.mi)
        if alerts is not None and alerts.last_wall is not None and time.time() - alerts.last_wall < 20:
            fr.update(phase="alarm", headline="跌倒警報", alarm_text=alerts.last_text)
        elif qa is not None and qa.state == UNAVAILABLE:
            fr.update(phase="unavailable", headline="無法判定：" + "、".join(qa.reasons))
        elif qa is not None and qa.state == DEGRADED:
            fr.update(phase="degraded", headline="監測中（品質下降）")
        else:
            fr.update(phase="ok", headline="監測中")
    # 熱圖：和基準的差異（%），最近 30 秒，前面不足的補 0（和視窗版一樣）
    n_col = int(LIVE_SPAN * FS)
    m = eng.sm.T >= t0
    z = (eng.sm.X[m] - ref).T[:, -n_col:]
    if z.shape[1] < n_col:
        z = np.hstack([np.zeros((z.shape[0], n_col - z.shape[1]), np.float32), z])
    z = z.reshape(HEAT_ROWS, 114 // HEAT_ROWS, HEAT_COLS, n_col // HEAT_COLS).mean(axis=(1, 3))
    fr["heat"] = np.clip(np.round(z), -25, 25).astype(int).tolist()
    # 動作指數 ÷ 基準（每 0.1 秒一點）、候選點
    mm = eng.mi.T >= t0
    base = base if base > 0 else 1.0
    fr["mi"] = [[round(float(t - now), 2), round(float(v / base), 3)] for t, v in zip(eng.mi.T[mm], eng.mi.X[mm])]
    for c, p, a in eng.cands:
        if c >= t0 and eng.mi.n:
            i = int(np.clip(np.searchsorted(eng.mi.T, c), 0, eng.mi.n - 1))
            fr["cands"].append([round(float(c - now), 2), round(float(eng.mi.X[i] / base), 3), round(float(p), 3), bool(a)])
    return fr


class LiveWriter:
    """每 every 秒寫一次 live_frame（先寫暫存檔再換名字：儀表板不會讀到寫一半的檔案）。
    寫檔出錯只印一次、不中斷偵測——網頁是附加的，警報才是主要功能"""

    def __init__(self, path, every=0.5):
        self.path, self.every, self.next, self.warned = path, every, 0.0, False
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def __call__(self, eng, alerts, reader, qa, mode, t0_wall):
        if time.time() < self.next:
            return
        self.next = time.time() + self.every
        try:
            fr = live_frame(eng, alerts, reader, qa, mode, t0_wall)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(fr, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self.path)
        except Exception as e:  # noqa: BLE001
            if not self.warned:
                print(f"[即時畫面] 寫 {self.path} 失敗（不影響偵測）：{type(e).__name__}: {e}", flush=True)
                self.warned = True


def run_gui(eng, q, alerts, reader, snapshot=None, seconds=0.0, mode="bathroom", watcher=None, live=None):
    import matplotlib
    if snapshot:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(12, 8))
    gs = fig.add_gridspec(3, 1, height_ratios=[0.8, 1.6, 1.6], hspace=0.35)
    ax0, ax1, ax2 = fig.add_subplot(gs[0]), fig.add_subplot(gs[1]), fig.add_subplot(gs[2])
    ax0.set_axis_off()
    status = ax0.text(0.5, 0.5, "", ha="center", va="center", fontsize=26, weight="bold",
                      transform=ax0.transAxes)
    head = fig.text(0.01, 0.985, "", ha="left", va="top", fontsize=11, color="#222")
    sub = ax0.text(0.5, 0.02, "", ha="center", va="bottom", fontsize=11, transform=ax0.transAxes, color="#333")
    SPAN = 30.0
    img = ax1.imshow(np.zeros((114, int(SPAN * FS))), aspect="auto", origin="lower", cmap="RdBu_r",
                     vmin=-25, vmax=25, extent=[-SPAN, 0, 0, 114])
    ax1.set_ylabel("子載波")
    ref_zh = "現場基準" if mode in ONSITE else "空浴室"
    ax1.set_title(f"WiFi CSI（和{ref_zh}的差異，%）", fontsize=11)
    line, = ax2.plot([], [], color="#264653", lw=1.5)
    ax2.axhline(1, color="k", lw=0.7)
    thr_line = ax2.axhline(3.5, color="#e76f51", ls="--", lw=1)
    ax2.set_yscale("log")
    ax2.set_ylim(0.3, 60)
    ax2.set_xlim(-SPAN, 0)
    ax2.set_xlabel("秒（0 = 現在）")
    ax2.set_ylabel(f"動作指數 ÷ {ref_zh}")
    ax2.grid(alpha=0.3)
    ax2.set_title("動作指數（虛線 = 跌倒候選門檻；點 = 模型判斷過的候選）", fontsize=11)
    marks = ax2.scatter([], [], s=60, zorder=5)

    def update(_):
        drain(q, eng)
        qa = watcher.tick() if watcher else None
        if live is not None:
            live(eng, alerts, reader, qa, mode, T0)
        cal_txt = f"{eng.cal.mi:.3f}" if eng.cal is not None else "校正中"
        if qa is not None:
            head.set_text(f"{MODE_ZH.get(mode, mode)}｜封包 {qa.pkt_rate:4.0f} 筆/秒｜遺失 {qa.loss:5.1%}｜"
                          f"校正基準 {cal_txt}｜觀察品質：{qa.text()}")
        else:
            head.set_text(f"{MODE_ZH.get(mode, mode)}｜校正基準 {cal_txt}｜觀察品質閘門：關閉")
        if not eng.sm.n:
            status.set_text("等待 B 的資料…")
            return
        now = eng.sm.T[-1]
        t0 = now - SPAN
        if eng.cal is None:
            left = eng.cal_sec - (now - (eng.t_start or now))
            where = "現場" if mode in ONSITE else "浴室"
            status.set_text(f"校正中：請保持{where}沒人（{max(left, 0):.0f} 秒）")
            fig.patch.set_facecolor("#e9ecef")
            ref = eng.sm.X.mean(axis=0)
            base = np.median(eng.mi.X) if eng.mi.n else 1.0
        else:
            ref, base = eng.cal.profile, eng.cal.mi
            alarm_on = alerts.last_wall is not None and time.time() - alerts.last_wall < 20
            if alarm_on:
                status.set_text(f"【跌倒警報】{alerts.last_text}")
                fig.patch.set_facecolor("#ffb3a7")
            elif qa is not None and qa.state == UNAVAILABLE:
                status.set_text(f"無法判定：{'、'.join(qa.reasons)}")
                fig.patch.set_facecolor("#cfd2d6")
            elif qa is not None and qa.state == DEGRADED:
                status.set_text("監測中（品質下降）")
                fig.patch.set_facecolor("#fff3b0")
            else:
                status.set_text("監測中")
                fig.patch.set_facecolor("#d8f3dc")
            st = f"活動狀態（參考）：{CN.get(eng.state, '…')}　｜　" if mode not in ONSITE else ""
            sub.set_text(f"{st}已判斷候選 {len(eng.cands)} 個、警報 "
                         f"{sum(a for _, _, a in eng.cands)} 次　｜　每秒 {reader.n_ok / max(time.time() - T0, 1):.0f} 筆")
            thr_line.set_ydata([eng.k, eng.k])
        m = eng.sm.T >= t0
        z = (eng.sm.X[m] - ref).T
        pad = int(SPAN * FS) - z.shape[1]
        if pad > 0:
            z = np.hstack([np.zeros((114, pad)), z])
        img.set_data(z[:, -int(SPAN * FS):])
        mm = eng.mi.T >= t0
        line.set_data(eng.mi.T[mm] - now, eng.mi.X[mm] / base)
        cs = [(c - now, p, a) for c, p, a in eng.cands if c >= t0]
        if cs and eng.cal is not None:
            i_mi = np.searchsorted(eng.mi.T, [c + now for c, _, _ in cs]).clip(0, eng.mi.n - 1)
            marks.set_offsets(np.c_[[c for c, _, _ in cs], eng.mi.X[i_mi] / base])
            marks.set_color(["#d00000" if a else "#2a9d8f" for _, _, a in cs])
        else:
            marks.set_offsets(np.empty((0, 2)))

    T0 = time.time()
    if snapshot:                       # 不開視窗：跑 seconds 秒，每 0.2 秒更新一次，最後存圖（測試用）
        k, saved = 0, False
        while time.time() - T0 < seconds:
            update(k)
            k += 1
            if not saved and alerts.last_wall is not None:
                fig.savefig(snapshot.replace(".png", "_alarm.png"), dpi=80, facecolor=fig.get_facecolor())
                saved = True
            time.sleep(0.2)
        fig.savefig(snapshot, dpi=80, facecolor=fig.get_facecolor())
        return
    _anim = FuncAnimation(fig, update, interval=200, cache_frame_data=False)  # noqa: F841
    fig.canvas.manager.set_window_title("WiFi CSI 浴室跌倒偵測")
    plt.show()


# ---------------- 重播驗證 ----------------
GAP_SPLIT = 0.5   # 重播時兩筆封包相隔超過這麼久（秒）就切開分批，讓閘門先評估斷線那幾秒


def chunks(th, n, split_gaps=False):
    """把封包切成每批 n 筆（模擬即時時每 0.1 秒收到一批）。
    split_gaps：一批裡如果有斷線，從斷線處切開。否則斷線前後的封包會一起餵進去，
    模型在閘門還沒評估斷線那幾秒之前就先下判斷（12/15 gate_check 在 S03 抓到；實機每秒都會評估，不受影響）"""
    cuts = set(range(0, len(th), n))
    if split_gaps and len(th) > 1:
        cuts |= set((np.flatnonzero(np.diff(th) > GAP_SPLIT) + 1).tolist())
    cuts = sorted(cuts) + [len(th)]
    return list(zip(cuts[:-1], cuts[1:]))


def replay(path, model, chunk=9, t_from=None, gate=None, cal_sec=CAL_SEC, d=None):
    """t_from（Mac 時間）：從這個時間開始餵，模擬「浴室沒人時才按下啟動」
    gate：品質閘門（可選）。用錄製時的 t_host 當時鐘，每 1 秒評估一次；d：已讀好的資料（人為掉包測試用）"""
    d = load_csv(path) if d is None else d
    if t_from is not None:
        k = d["th"] >= t_from
        d = {key: (v[k] if isinstance(v, np.ndarray) and len(v) == len(k) else v) for key, v in d.items()}
    logs = []
    eng = Engine(model, on_alarm=lambda c, p: None, log=lambda s: (logs.append(s), print(s)), gate=gate,
                 cal_sec=cal_sec)
    t0 = time.time()
    next_eval = d["th"][0] + 1.0
    for a, b in chunks(d["th"], chunk, split_gaps=gate is not None):
        if gate is not None:
            th = d["th"][a:b]
            while next_eval <= th[0]:                         # 資料中斷：中間沒有封包的秒數也要評估
                gate.evaluate(next_eval, calibrated=eng.cal is not None)
                next_eval += 1.0
            gate.add_packets(th, d["ids"][a:b])
            eng.gate_now = th[-1]
            n0 = eng.mi.g0 + eng.mi.n
        eng.feed(d["lts"][a:b], d["agc"][a:b], d["fft"][a:b], d["raw"][a:b])
        if gate is not None:
            new = eng.mi.g0 + eng.mi.n - n0
            if 0 < new <= eng.mi.n:
                gate.add_mi(eng.mi.X[-new:])
    print(f"重播 {len(d['lts'])} 筆（{len(d['lts']) / 90:.0f} 秒的資料）用了 {time.time() - t0:.1f} 秒")
    return d, eng


def main():
    ap = argparse.ArgumentParser(description="即時跌倒偵測")
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--baud", type=int, default=BAUD)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--replay", help="重播錄好的 csi.csv（驗證用）")
    ap.add_argument("--no-gui", action="store_true")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--simulate", help="不接板子：把錄好的 csi.csv 照時間送進畫面（測試、預演用）")
    ap.add_argument("--speed", type=float, default=1.0, help="--simulate 的倍速")
    ap.add_argument("--from-sec", type=float, default=0.0, help="--simulate 從檔案第幾秒開始")
    ap.add_argument("--snapshot", help="不開視窗，跑 --seconds 秒後把畫面存成這個 png（測試用）")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--mode", choices=["bathroom", "booth", "table"], default="bathroom",
                    help="bathroom：凍結的 RF（預設）；booth：展場模式（現場校正＋規則，config/booth.yaml）")
    ap.add_argument("--calib-sec", type=float, default=CAL_SEC, help="校正秒數（預設 60；展場可用 20～30）")
    ap.add_argument("--no-gate", action="store_true", help="關掉觀察品質閘門（重現初賽重播驗證時用）")
    ap.add_argument("--no-events", action="store_true", help="不寫事件紀錄 data/events.db（W4）")
    ap.add_argument("--test-notify", action="store_true", help="送一則測試推播（Discord／Telegram）就結束")
    ap.add_argument("--live-json", default=LIVE_PATH,
                    help="儀表板「即時偵測」頁的畫面資料（預設 data/live_frame.json；給空字串就不寫）")
    args = ap.parse_args()
    if args.test_notify:
        a = Alerts(voice=False)
        if not a.channels():
            raise SystemExit("沒有設定推播：設環境變數 DISCORD_WEBHOOK_URL，或建立 config/notify.local.json")
        msg = f"【測試】浴室守護系統推播測試（{datetime.now():%m/%d %H:%M:%S}），收到代表推播設定正確。"
        print(f"送到：{'、'.join(a.channels())}\n{msg}")
        a._push(msg, wait=True)
        return
    if args.mode == "booth":
        rule = BoothRule()
        model = rule.as_model()
        print(f"展場模式：規則 {rule.cfg}（config/booth.yaml；浴室模型不使用）")
    else:
        import joblib
        if args.mode == "table" and args.model == MODEL:
            args.model = TABLE_MODEL
        if not os.path.exists(args.model):
            raise SystemExit(f"找不到模型 {os.path.relpath(args.model, ROOT)}"
                             + ("：先跑 python ml/train_demo.py --train table/T01" if args.mode == "table" else ""))
        model = joblib.load(args.model)
        print(f"模型：{os.path.relpath(args.model, ROOT)}｜候選 {model['k_cand']} 倍、門檻 {model['fall_threshold']:.2f}、"
              f"平滑 {model['smooth']} 點")
    gate = None if args.no_gate else QualityGate(load_config())
    print("觀察品質閘門：" + ("關閉" if gate is None else "開啟（config/quality_gate.yaml）"))
    if args.replay:
        _, eng = replay(args.replay, model, gate=gate, cal_sec=args.calib_sec)
        if gate is not None:
            print("品質狀態比例：" + "、".join(f"{k} {v:.1%}" for k, v in gate.summary().items())
                  + f"｜因品質不足沒發的警報 {len(eng.suppressed)} 次")
        return
    day = datetime.now().strftime("%Y%m%d")
    os.makedirs(os.path.join(ROOT, "data", "raw", day), exist_ok=True)
    save = os.path.join(ROOT, "data", "raw", day, f"realtime_{datetime.now():%H%M%S}.csv")
    q = queue.Queue()
    alerts = Alerts(voice=not args.no_voice, prefix="【重播展示：浴室錄製資料】" if args.simulate else "")
    print("推播：" + ("、".join(alerts.channels()) or "沒有設定（只用畫面和語音）"))
    tracker = None
    mode = "replay" if (args.simulate and args.mode == "bathroom") else args.mode
    if not args.no_events:
        from event_store import STATUS_PATH, StateTracker, connect
        mver = "booth-rule" if args.mode == "booth" else os.path.splitext(os.path.basename(args.model))[0]
        tracker = StateTracker(connect(), "replay" if args.simulate else "live", mver,
                               status_path=STATUS_PATH, mode=mode)
        print(f"事件紀錄：data/events.db（來源 {tracker.source}）；儀表板：python app/dashboard.py")

    def on_alarm(c, p):
        alerts(c, p)
        if tracker is not None:
            lag = max(0.0, float(eng.mi.T[-1] - c)) if eng.mi.n else 0.0     # 警報在尖峰後 7.5 秒才判斷 → 回推
            q_now = watcher.q.as_dict() if (watcher is not None and watcher.q is not None) else None
            tracker.alarm(time.time() - lag, p, notified=bool(alerts.channels()), quality=q_now)

    eng = Engine(model, on_alarm=on_alarm, gate=gate, cal_sec=args.calib_sec)
    if args.simulate:
        d0 = load_csv(args.simulate)
        reader = SimReader(args.simulate, q, args.speed, t_from=d0["th"][0] + args.from_sec)
        save = args.simulate
        print(f"模擬：{os.path.relpath(args.simulate, ROOT)}（{args.speed:g} 倍速，從第 {args.from_sec:g} 秒開始）")
    else:
        reader = SerialReader(args.port, args.baud, q, save)
        print(f"原始資料存到 {os.path.relpath(save, ROOT)}")
    reader.start()
    watcher = GateWatcher(eng, reader, alerts, tracker) if (gate is not None or tracker is not None) else None
    live = LiveWriter(args.live_json) if args.live_json else None
    if live is not None:
        print(f"即時畫面：{os.path.relpath(os.path.abspath(args.live_json), ROOT)}（儀表板「即時偵測」頁）")
    try:
        if args.snapshot:
            run_gui(eng, q, alerts, reader, snapshot=args.snapshot, seconds=args.seconds, mode=mode, watcher=watcher,
                    live=live)
        elif args.no_gui:
            last, t0_wall = None, time.time()
            while True:
                drain(q, eng)
                qa = watcher.tick() if watcher else None
                if live is not None:
                    live(eng, alerts, reader, qa, mode, t0_wall)
                if qa is not None and qa.state != last:
                    print(f"[觀察品質] {qa.text()}", flush=True)
                    last = qa.state
                time.sleep(0.1)
        else:
            run_gui(eng, q, alerts, reader, mode=mode, watcher=watcher, live=live)
    except KeyboardInterrupt:
        pass
    finally:
        reader.alive = False
        time.sleep(0.3)
        if tracker is not None:
            tracker.close()
        print(f"\n結束：候選 {len(eng.cands)} 個、警報 {sum(a for _, _, a in eng.cands)} 次｜資料 {os.path.relpath(save, ROOT)}")


if __name__ == "__main__":
    main()
