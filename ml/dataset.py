"""
dataset.py — 讀前處理好的 session，把標籤變成「每個取樣點的類別」、「跌倒事件」、「2 秒視窗」
規則版、Random Forest、1D-CNN 都從這裡拿資料，切法、標法完全一樣，比較才公平。

  sess = load_session("S01")          # 或 "nb/S01"、或 npz 路徑
  sess.t, sess.x                      # 100 Hz 的時間（Mac 時間）和 114 個子載波的正規化振幅
  sess.y                              # 每個點的類別（-1 = 沒標籤／換位置／不確定）
  sess.falls                          # 跌倒事件：尖峰時間、受試者、方向、區域、是否弱
  W = make_windows(sess)              # 2 秒視窗、每 0.5 秒一個：起點 index、類別、跌倒事件編號
"""
import csv
import json
import os
from dataclasses import dataclass, field

import numpy as np

from prep import FS, PROCESSED, ROOT, causal_smooth, motion_index

CLASSES = ["empty", "active", "still", "fall", "lying"]
C = {c: i for i, c in enumerate(CLASSES)}
FALL_HALF = 1.0              # 跌倒標籤 = 尖峰前後各 1 秒（和 check_session 一樣）
# 弱對齊的跌倒：在語音前 0.5 秒～後 4.5 秒重新找尖峰。S01 試過從前 3 秒開始找，
# 會抓到「站好」時調整位置的動作（P1 往後倒淋浴區：語音前 2.3 秒有 12 倍尖峰，但那時還站著）
WEAK_SEARCH = (-0.5, 4.5)


@dataclass
class Session:
    name: str
    t: np.ndarray
    x: np.ndarray
    ok: np.ndarray
    seg: np.ndarray
    meta: dict
    rows: list
    y: np.ndarray = None
    falls: list = field(default_factory=list)

    @property
    def labeled_seconds(self):
        return float(np.sum(self.y >= 0)) / FS


def _find_npz(name):
    if name.endswith(".npz"):
        return name
    if "/" in name:
        return os.path.join(PROCESSED, name + ".npz")
    hits = [os.path.join(PROCESSED, b, name + ".npz") for b in sorted(os.listdir(PROCESSED))
            if os.path.exists(os.path.join(PROCESSED, b, name + ".npz"))]
    if len(hits) != 1:
        raise FileNotFoundError(f"找不到（或不只一個）{name}.npz：{hits}；先跑 python ml/prep.py")
    return hits[0]


def load_session(name, smooth=1):
    """smooth：因果移動平均的點數（1 = 不平滑）。訓練和即時推論要用一樣的值。"""
    z = np.load(_find_npz(name))
    meta = json.loads(str(z["meta"]))
    with open(os.path.join(ROOT, meta["source"], "labels_aligned.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["t_start"], r["t_end"], r["bad"] = float(r["t_start"]), float(r["t_end"]), int(r["bad"])
    s = Session(f"{meta['bath']}/{meta['session']}", z["t"], z["x"].astype(np.float32), z["ok"], z["seg"],
                meta, rows)
    _label(s)        # 標籤用「沒平滑」的訊號找跌倒尖峰 → 標籤不會因為模型的平滑設定而改變
    if smooth > 1:   # 每段分開平滑，不跨過 B 重開的地方
        s.x = np.concatenate([causal_smooth(s.x[s.seg == g], smooth) for g in np.unique(s.seg)])
    s.meta["smooth"] = smooth
    return s


def mi_track(s, win_s=0.5, hop=FS // 10):
    """整個 session 的動作指數（每 0.1 秒一個，因果、每段分開算）。回傳 (時間, 值)"""
    tm, mi = [], []
    for g in np.unique(s.seg):
        k = np.where(s.seg == g)[0]
        idx, v = motion_index(s.x[k], int(win_s * FS), hop)
        tm.append(s.t[k][idx]); mi.append(v)
    return np.concatenate(tm), np.concatenate(mi)


def eval_spans(s, subjects=None):
    """評估用的時間範圍：所有沒作廢的標籤列（含換位置），可只取某些受試者。
    區塊之間（準備倒數、等按 Enter）沒有標籤，不算。subjects=None → 全部，含開頭結尾沒人"""
    return [(r["t_start"], r["t_end"]) for r in s.rows
            if not r["bad"] and (subjects is None or r["subject"] in subjects)]


def _span(t, a, b):
    return slice(int(np.searchsorted(t, a)), int(np.searchsorted(t, b)))


def _label(s):
    """標籤表 → 每點類別 + 跌倒事件。
    對齊成功的跌倒：用 check_session 找到的尖峰（labels_aligned.csv 的 fall 區間中點）。
    弱對齊的跌倒（aligned=0）：用這裡的動作指數，在 WEAK_SEARCH 範圍重新找最高點，標成 weak。
    跌倒區間 = 尖峰 ±1 秒；原本語音排的跌倒時段其他部分標 -1（不確定）；
    倒得比語音早的，倒下後到「躺著」開始之間補標 lying。"""
    t = s.t
    y = np.full(len(t), -1, np.int8)
    for r in s.rows:
        if r["bad"] or r["label"] not in C:
            continue
        y[_span(t, r["t_start"], r["t_end"])] = C[r["label"]]
    tm, mi = mi_track(s)
    for k, r in enumerate(s.rows):
        if r["label"] != "fall" or r["bad"]:
            continue
        aligned = r.get("aligned") == "1"
        if aligned:
            peak = (r["t_start"] + r["t_end"]) / 2
        else:
            m = (tm >= r["t_start"] + WEAK_SEARCH[0]) & (tm <= r["t_start"] + WEAK_SEARCH[1])
            peak = float(tm[m][np.argmax(mi[m])]) if m.any() else r["t_start"] + 1.5
        y[_span(t, r["t_start"], r["t_end"])] = -1
        y[_span(t, peak - FALL_HALF, peak + FALL_HALF)] = C["fall"]
        nxt = s.rows[k + 1] if k + 1 < len(s.rows) and s.rows[k + 1]["block"] == r["block"] else None
        if nxt and nxt["label"] == "lying" and peak + FALL_HALF < nxt["t_start"]:
            y[_span(t, peak + FALL_HALF, nxt["t_start"])] = C["lying"]
        zone = r["detail"].split("_")[-1]
        s.falls.append({"peak": peak, "subject": r["subject"], "detail": r["detail"],
                        "direction": r["detail"].split("_")[1], "zone": zone, "weak": not aligned,
                        "cue": r["t_start"] if not aligned else None,
                        "lying_end": nxt["t_end"] if nxt else peak + 10})
    y[~s.ok] = -1
    s.y = y


def make_windows(s, win_s=2.0, hop_s=0.5, margin_s=0.3, starts=None, keep_unlabeled=False, t_min=None):
    """切視窗。標法：
      1. 視窗裡含有跌倒尖峰（離邊緣至少 margin_s 秒）→ fall（記下是第幾次跌倒）
      2. 碰到跌倒區間但沒含尖峰 → 丟掉（只看到半個跌倒，標什麼都不對）
      3. 其他：某一類佔視窗一半以上 → 那一類；否則丟掉（大多是換位置、沒標籤）
      跨過 B 重開或內插空洞的視窗一定丟掉。
    starts：指定起點（例如 fall_aug_starts 的結果）；不給就從頭每 hop_s 秒切一個
    keep_unlabeled=True：第 2、3 種要丟的改成 y = -1 留著（事件評估要「每個時間點」都有預測）
    t_min：起點早於這個時間的不要（例如校正用的前 20 秒）
    回傳 dict：start、tc（視窗中心時間）、y、fall_id（不是跌倒 = -1）、subject、block、detail、
              owner（視窗中心時「最近開始的那一列」的受試者；區塊之間的空檔也算給上一個人）"""
    W, H, M = int(win_s * FS), int(hop_s * FS), int(margin_s * FS)
    peaks = np.searchsorted(s.t, [f["peak"] for f in s.falls]) if s.falls else np.array([], int)
    row_of = np.full(len(s.t), -1, np.int32)        # 每個點屬於哪一列標籤
    for k, r in enumerate(s.rows):
        if not r["bad"]:
            row_of[_span(s.t, r["t_start"], r["t_end"])] = k
    row_starts = np.array([r["t_start"] for r in s.rows])
    if starts is None:
        starts = range(0, len(s.t) - W + 1, H)
    out = {k: [] for k in ("start", "tc", "y", "fall_id", "subject", "block", "detail", "owner")}
    for st in starts:
        en = st + W
        if st < 0 or en > len(s.t) or s.seg[st] != s.seg[en - 1] or not s.ok[st:en].all():
            continue
        if t_min is not None and s.t[st] < t_min:
            continue
        yy = s.y[st:en]
        inside = np.where((peaks >= st + M) & (peaks < en - M))[0]
        if len(inside):
            lab, fid = C["fall"], int(inside[0])
        elif np.any(yy == C["fall"]):
            lab, fid = -1, -1
        else:
            cnt = np.bincount(yy[yy >= 0], minlength=len(CLASSES))
            lab, fid = int(np.argmax(cnt)), -1
            if cnt[lab] < W / 2:
                lab = -1
        if lab < 0 and not keep_unlabeled:
            continue
        tc = float(s.t[st + W // 2])
        mid = row_of[st + W // 2]
        r = s.rows[mid] if mid >= 0 else {"subject": "", "block": "", "detail": ""}
        if fid >= 0:
            r = {"subject": s.falls[fid]["subject"], "block": "fall_" + s.falls[fid]["zone"],
                 "detail": s.falls[fid]["detail"]}
        k = int(np.searchsorted(row_starts, tc, side="right")) - 1
        out["start"].append(st); out["tc"].append(tc); out["y"].append(lab); out["fall_id"].append(fid)
        out["subject"].append(r["subject"]); out["block"].append(r["block"]); out["detail"].append(r["detail"])
        out["owner"].append(s.rows[k]["subject"] if k >= 0 else "")
    return {k: np.array(v) for k, v in out.items()}


def fall_aug_starts(s, win_s=2.0, margin_s=0.3, hop_s=0.1):
    """訓練用：每次跌倒附近改成每 0.1 秒切一個視窗（只要尖峰在視窗裡、離邊緣 ≥ margin_s）。
    每次跌倒從約 3 個視窗變成約 14 個，緩和「跌倒只佔 1.7%」的不平衡。測試時不要用。"""
    W, M, H = int(win_s * FS), int(margin_s * FS), max(1, int(hop_s * FS))
    out = []
    for f in s.falls:
        p = int(np.searchsorted(s.t, f["peak"]))
        out += list(range(p - W + M + 1, p - M + 1, H))
    return out


def loso_groups(W, subjects, purge_s=1.0):
    """留一人的分組（視窗用）：受試者的視窗 → 那個人；沒人的視窗（開頭、結尾）切成幾段輪流分給各折。
    段和段交界前後 1 秒的視窗丟掉（分組 = ""），避免訓練和測試的視窗重疊（相鄰視窗有 1.5 秒是同一段資料）。
    回傳每個視窗的分組（"" = 不用）"""
    g = np.where(np.isin(W["subject"], subjects) & (W["y"] >= 0), W["subject"], "").astype(object)
    for blk in ("empty_start", "empty_end"):
        m = (W["block"] == blk) & (W["y"] == C["empty"])
        if not m.any():
            continue
        tc = W["tc"][m]
        edges = np.linspace(tc.min(), tc.max() + 1e-6, len(subjects) + 1)
        k = np.clip(np.searchsorted(edges, tc, side="right") - 1, 0, len(subjects) - 1)
        near = np.min(np.abs(tc[:, None] - edges[None, 1:-1]), axis=1) < purge_s if len(subjects) > 1 \
            else np.zeros(len(tc), bool)
        g[np.where(m)[0]] = np.where(near, "", np.array(subjects, dtype=object)[k])
    return g


CALIB_SEC = 20.0
# 動作指數的尺度基準（候選門檻 K 倍、候選特徵「× 沒人」都用它）
#   quiet       ：開頭沒人裡最安靜 20 秒的中位數（12/01 凍結版）
#   empty_median：整段開頭沒人的中位數（12/01 晚上看過 S02 之後的實驗：S02 的「沒人÷最安靜 20 秒」是 1.41，S01 是 1.14）
CALIB_MI = os.environ.get("CALIB_MI", "quiet")


@dataclass
class Calib:
    profile: np.ndarray     # 空房間每個子載波的平均振幅（114,）
    t0: float               # 校正用的時段
    t1: float
    mi: float               # 空房間的動作指數（中位數），候選門檻用它的倍數

    def overlaps(self, tc, half=1.0):
        """視窗（中心 tc、前後各 half 秒）有沒有碰到校正時段 → 碰到的不拿來訓練或評估"""
        return (np.asarray(tc) + half > self.t0) & (np.asarray(tc) - half < self.t1)


def calibration(s, sec=CALIB_SEC, step=5.0):
    """校正：在開頭沒人的那段裡，挑「最安靜的」連續 sec 秒，當作空房間的基準。
    實際使用時就是裝機後先錄 1 分鐘沒人的資料，程式自己挑最安靜的 20 秒。
    為什麼不直接用最前面 20 秒：S01 開頭沒人的前 30 秒，動作指數是後面的 1.5～2.5 倍
    （推測按完 Enter 的人還站在門外、靠近門邊的 B），拿它當基準，門檻會整個被抬高。"""
    r = next(r for r in s.rows if r["label"] == "empty" and not r["bad"])
    tm, mi = mi_track(s)
    best = None
    for a in np.arange(r["t_start"], r["t_end"] - sec + 1e-6, step):
        m = (tm >= a) & (tm < a + sec)
        if m.sum() and (best is None or np.median(mi[m]) < best[1]):
            best = (a, float(np.median(mi[m])))
    t0 = best[0]
    mi_base = best[1]
    if CALIB_MI == "empty_median":
        m = (tm >= r["t_start"] + 1.0) & (tm < r["t_end"])
        mi_base = float(np.median(mi[m]))
    elif CALIB_MI != "quiet":
        raise ValueError(f"CALIB_MI={CALIB_MI}")
    return Calib(s.x[_span(s.t, t0, t0 + sec)].mean(axis=0), t0, t0 + sec, mi_base)


if __name__ == "__main__":
    import sys
    s = load_session(sys.argv[1] if len(sys.argv) > 1 else "S01")
    print(f"{s.name}：{len(s.t)} 點（{len(s.t) / FS / 60:.1f} 分鐘），有標籤 {s.labeled_seconds / 60:.1f} 分鐘")
    print("每點類別（秒）：", {c: round(float(np.sum(s.y == i)) / FS) for i, c in enumerate(CLASSES)})
    print(f"跌倒事件 {len(s.falls)} 次（弱 {sum(f['weak'] for f in s.falls)} 次）：")
    for f in s.falls:
        if f["weak"]:
            print(f"   弱：{f['subject']} {f['detail']:<18} 尖峰在語音後 {f['peak'] - f['cue']:+.2f} 秒")
    w = make_windows(s)
    print(f"視窗 {len(w['y'])} 個：", {c: int(np.sum(w['y'] == i)) for i, c in enumerate(CLASSES)},
          f"｜含到的跌倒事件 {len(set(w['fall_id'][w['fall_id'] >= 0]))}/{len(s.falls)}")
