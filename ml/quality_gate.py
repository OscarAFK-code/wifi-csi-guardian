"""
quality_gate.py — 觀察品質閘門（決賽 W2）：看不清楚的時候，系統說「我不確定」，而不是亂猜
比喻：體溫計放歪了就不要報體溫，先說「量不到，請重量」。

三態：
  OK           品質正常，照常判斷「正常／警報」
  DEGRADED     品質下降（例如遺失 10～25%），照常判斷，但畫面黃色提示
  UNAVAILABLE  品質不足（資料中斷、封包太少、遺失太多、環境太吵、還沒校正），停止判斷、不發跌倒警報

指標（每 1 秒算一次，全部用「主機時間」t_host：USB 被拔掉時 B 不送資料，B 的時鐘也停了，只有主機時間會繼續走）：
  gap_s        距離上一筆封包幾秒（資料中斷）
  pkt_rate     最近 rate_win_s 秒，每秒收到幾筆
  loss         最近 loss_win_s 秒，A 的流水號跳號比例（id 是 A 送的編號，跳號 = 沒收到）
  noise_ratio  最近 noise_win 個動作指數裡最安靜的 noise_pct% ÷ 校正值（「底噪」）
               不直接用動作指數：人在走動時本來就 2～3 倍，那不是品質差。人總會停下來；
               底噪一直偏高 = 環境變吵、板子被碰到、旁邊一直有人經過
這個模組只用 numpy，不需要模型，可以單獨測試（tests/test_quality_gate.py）。
門檻寫在 config/quality_gate.yaml，依據見 results/finals/quality_gate.md。
"""
import os
from collections import deque
from dataclasses import dataclass, field

import numpy as np

OK, DEGRADED, UNAVAILABLE = "OK", "DEGRADED", "UNAVAILABLE"
ZH = {OK: "正常", DEGRADED: "品質下降", UNAVAILABLE: "無法判定"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config", "quality_gate.yaml")

DEFAULTS = {
    "rate_win_s": 2.0,         # 封包率的視窗
    "loss_win_s": 5.0,         # 遺失率的視窗（太短的話一次掉 1 筆就跳很多）
    "noise_win": 300,          # 底噪：最近 300 個動作指數（每 0.1 秒一個 = 30 秒）
    "noise_pct": 10,
    "recover_s": 3.0,          # 變差馬上反應；變好要連續這麼久才恢復（避免燈號一直閃）
    "unavailable": {"gap_s": 3.0, "pkt_rate": 50.0, "loss": 0.25, "noise_ratio": 3.0},
    "degraded": {"pkt_rate": 80.0, "loss": 0.10, "noise_ratio": 2.0},
}


def load_config(path=CONFIG):
    """讀 yaml；沒有 PyYAML 時用簡單的 key: value 解析（只支援兩層），檔案不存在就用預設值"""
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    if not path or not os.path.exists(path):
        return cfg
    try:
        import yaml
        with open(path, encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
    except ImportError:
        user, cur = {}, None
        with open(path, encoding="utf-8") as f:
            for line in f:
                s = line.split("#", 1)[0].rstrip()
                if not s.strip() or ":" not in s:
                    continue
                k, v = (x.strip() for x in s.split(":", 1))
                if not line.startswith((" ", "\t")):
                    cur = None
                    if v == "":
                        cur = user.setdefault(k, {})
                        continue
                    user[k] = float(v)
                elif cur is not None:
                    cur[k] = float(v)
    for k, v in user.items():
        if isinstance(v, dict):
            cfg.setdefault(k, {}).update(v)
        else:
            cfg[k] = v
    return cfg


@dataclass
class Quality:
    state: str
    reasons: list = field(default_factory=list)
    pkt_rate: float = 0.0
    loss: float = 0.0
    gap_s: float = 0.0
    noise_ratio: float = float("nan")

    def text(self):
        r = "、".join(self.reasons)
        return ZH[self.state] + (f"：{r}" if r else "")

    def as_dict(self):
        """Event Schema（docs/architecture/event_schema.md）的 quality 欄位"""
        nr = None if np.isnan(self.noise_ratio) else round(float(self.noise_ratio), 3)
        return {"pkt_rate": round(self.pkt_rate, 1), "loss": round(self.loss, 4),
                "noise_ratio": nr, "gap_s": round(self.gap_s, 2), "state": self.state}


def classify(m, cfg, calibrated=True):
    """指標 → (狀態, 原因)。最嚴重的優先；原因全部列出，畫面上直接顯示"""
    u, d = cfg["unavailable"], cfg["degraded"]
    if not calibrated:
        return UNAVAILABLE, ["校正中"]
    if m["gap_s"] > u["gap_s"] or (m["gap_s"] > 1.0 and m["pkt_rate"] < u["pkt_rate"]):
        return UNAVAILABLE, [f"資料中斷 {m['gap_s']:.0f} 秒"]      # 超過 1 秒完全沒資料、封包率也掉了 → 就是中斷
    bad = []
    if m["pkt_rate"] < u["pkt_rate"]:
        bad.append(f"封包太少 {m['pkt_rate']:.0f} 筆/秒")
    if m["loss"] > u["loss"]:
        bad.append(f"遺失 {m['loss']:.0%}")
    if m["noise_ratio"] > u["noise_ratio"]:
        bad.append(f"環境太吵（底噪 {m['noise_ratio']:.1f} 倍）")
    if bad:
        return UNAVAILABLE, bad
    warn = []
    if m["pkt_rate"] < d["pkt_rate"]:
        warn.append(f"封包偏少 {m['pkt_rate']:.0f} 筆/秒")
    if m["loss"] > d["loss"]:
        warn.append(f"遺失 {m['loss']:.0%}")
    if m["noise_ratio"] > d["noise_ratio"]:
        warn.append(f"環境偏吵（底噪 {m['noise_ratio']:.1f} 倍）")
    return (DEGRADED, warn) if warn else (OK, [])


class QualityGate:
    """餵封包（主機時間、A 的流水號）與動作指數，問 evaluate(now) 得到目前的品質"""

    RANK = {OK: 0, DEGRADED: 1, UNAVAILABLE: 2}

    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        keep = max(self.cfg["rate_win_s"], self.cfg["loss_win_s"]) + 1.0
        self.keep = keep
        self.t = deque()          # 封包的主機時間
        self.ids = deque()        # A 的流水號
        self.mi = deque(maxlen=int(self.cfg["noise_win"]))
        self.cal_mi = None
        self.last_t = None
        self.shown = Quality(UNAVAILABLE, ["等待資料"])
        self.good_since = None
        self.history = []         # (now, state)：重播驗證、統計 UNAVAILABLE 比例用
        self.unavail_until = -np.inf

    # ---------- 輸入 ----------
    def add_packets(self, t_host, ids):
        for a, b in zip(np.atleast_1d(t_host), np.atleast_1d(ids)):
            self.t.append(float(a))
            self.ids.append(int(b))
            self.last_t = float(a)
        while self.t and self.t[0] < self.last_t - self.keep:
            self.t.popleft()
            self.ids.popleft()

    def add_mi(self, values):
        self.mi.extend(np.atleast_1d(values).astype(float))

    def set_calibration(self, cal_mi):
        self.cal_mi = float(cal_mi) if cal_mi else None

    def reset(self):
        """B 重開、重新校正"""
        self.mi.clear()
        self.cal_mi = None

    # ---------- 指標 ----------
    def metrics(self, now):
        c = self.cfg
        t = np.fromiter(self.t, float)
        gap = (now - self.last_t) if self.last_t is not None else np.inf
        rate = float(((t > now - c["rate_win_s"]) & (t <= now)).sum() / c["rate_win_s"])
        loss = 0.0
        sel = np.fromiter(self.ids, np.int64)[t > now - c["loss_win_s"]]
        if len(sel) >= 2:
            d = np.diff(sel)
            d = d[d > 0]                      # 流水號倒退 = A 重開，那一段不算
            if len(d):
                loss = float(1 - len(d) / d.sum())
        nr = float("nan")
        if self.cal_mi and len(self.mi) >= max(10, self.mi.maxlen // 3):
            nr = float(np.percentile(np.fromiter(self.mi, float), c["noise_pct"]) / self.cal_mi)
        return {"gap_s": float(gap), "pkt_rate": rate, "loss": loss, "noise_ratio": nr}

    # ---------- 判斷（含遲滯：變差立刻反應，變好要穩定 recover_s 秒） ----------
    def evaluate(self, now, calibrated=None):
        if calibrated is None:
            calibrated = self.cal_mi is not None
        m = self.metrics(now)
        m_nan = dict(m, noise_ratio=(-1.0 if np.isnan(m["noise_ratio"]) else m["noise_ratio"]))
        raw_state, reasons = classify(m_nan, self.cfg, calibrated)
        cur = self.shown.state
        if self.RANK[raw_state] >= self.RANK[cur]:
            state, self.good_since = raw_state, None
        else:
            self.good_since = self.good_since if self.good_since is not None else now
            if now - self.good_since >= self.cfg["recover_s"]:
                state, self.good_since = raw_state, None
            else:
                state = cur
                reasons = self.shown.reasons + ["恢復中"] if "恢復中" not in self.shown.reasons else self.shown.reasons
        self.shown = Quality(state, reasons, m["pkt_rate"], m["loss"], m["gap_s"], m["noise_ratio"])
        if state == UNAVAILABLE:
            self.unavail_until = now
        self.history.append((now, state))
        return self.shown

    def blocked_since(self, now, lookback):
        """過去 lookback 秒內是否出現過 UNAVAILABLE：候選的特徵窗（尖峰前 4 秒～後 7.5 秒）碰到就不判斷"""
        return self.unavail_until >= now - lookback

    def summary(self):
        """各狀態佔的比例（每次 evaluate 算一筆）"""
        if not self.history:
            return {}
        s = [h[1] for h in self.history]
        return {k: s.count(k) / len(s) for k in (OK, DEGRADED, UNAVAILABLE)}
