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


def make_windows(s, win_s=2.0, hop_s=0.5, margin_s=0.3):
    """切視窗。標法：
      1. 視窗裡含有跌倒尖峰（離邊緣至少 margin_s 秒）→ fall（記下是第幾次跌倒）
      2. 碰到跌倒區間但沒含尖峰 → 丟掉（只看到半個跌倒，標什麼都不對）
      3. 其他：某一類佔視窗一半以上 → 那一類；否則丟掉（大多是換位置、沒標籤）
      跨過 B 重開或內插空洞的視窗也丟掉。
    回傳 dict：start（起點 index）、y、fall_id（不是跌倒 = -1）、subject、block、detail"""
    W, H, M = int(win_s * FS), int(hop_s * FS), int(margin_s * FS)
    peaks = np.searchsorted(s.t, [f["peak"] for f in s.falls]) if s.falls else np.array([], int)
    # 每個點屬於哪一列標籤（拿 subject / block / detail）
    row_of = np.full(len(s.t), -1, np.int32)
    for k, r in enumerate(s.rows):
        if not r["bad"]:
            row_of[_span(s.t, r["t_start"], r["t_end"])] = k
    out = {"start": [], "y": [], "fall_id": [], "subject": [], "block": [], "detail": []}
    for st in range(0, len(s.t) - W + 1, H):
        en = st + W
        if s.seg[st] != s.seg[en - 1] or not s.ok[st:en].all():
            continue
        yy = s.y[st:en]
        inside = np.where((peaks >= st + M) & (peaks < en - M))[0]
        if len(inside):
            lab, fid = C["fall"], int(inside[0])
        elif np.any(yy == C["fall"]):
            continue
        else:
            cnt = np.bincount(yy[yy >= 0], minlength=len(CLASSES))
            lab, fid = int(np.argmax(cnt)), -1
            if cnt[lab] < W / 2:
                continue
        mid = row_of[st + W // 2]
        r = s.rows[mid] if mid >= 0 else {"subject": "", "block": "", "detail": ""}
        if fid >= 0:
            r = {"subject": s.falls[fid]["subject"], "block": "fall_" + s.falls[fid]["zone"],
                 "detail": s.falls[fid]["detail"]}
        out["start"].append(st); out["y"].append(lab); out["fall_id"].append(fid)
        out["subject"].append(r["subject"]); out["block"].append(r["block"]); out["detail"].append(r["detail"])
    return {k: np.array(v) for k, v in out.items()}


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
