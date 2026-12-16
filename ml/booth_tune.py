"""
booth_tune.py — 展場模式規則（config/booth.yaml）的參數掃描【決賽方案 0，給預演當起點；不是成績】
問題：現場要「倒下後不動 7.5 秒」才判斷，能不能縮短觀察窗、放寬「不動」的條件？代價是多少誤報？
做法：用浴室的真實資料當參考（展場環境不同，最後一定要在預演時用現場資料確認）：
  - 跌倒：S01、S02、S03、S03b（48 次跌倒＋困難動作；離線路徑，和即時版一致，見 tests/test_prep_consistency.py）
    抓到 = 跌倒尖峰前 3～後 2 秒內有警報；誤報 = 有標籤時段（含困難動作）的其他警報（events.evaluate）
  - 日常使用：S04a（44 分鐘，照平常用浴室；即時引擎重播，從開頭沒人啟動、前 60 秒校正）
規則：候選（尖峰 ≥ 3.5 倍）→ 三條全中才警報：尖峰 ≥ peak_x_min、倒下後平均 ≤ post_mean_max、
      倒下後 < 2 倍的時間比例 ≥ post_frac_lt2_min；倒下後 = 尖峰後 2.5 ～ post_end 秒（警報延遲 ≈ post_end）
用法：python ml/booth_tune.py → results/finals/booth_tune.md、booth_tune.json
"""
import itertools
import json
import os

import numpy as np

import candidates as cands
import daily_use as du
import realtime as rt
from dataset import ROOT, calibration, load_session, mi_track
from events import evaluate, summarize
from prep import load_csv

FALL_SESSIONS = ["S01", "S02", "S03", "S03b"]
DAILY = os.path.join(ROOT, "data", "raw", "nb", "S04a_20261215")
POST_ENDS = [7.5, 6.0, 5.0]
GRID = {"peak_x_min": [3.5, 4.0, 5.0], "post_mean_max": [1.5, 1.8, 2.2, 2.6, 3.0],
        "post_frac_lt2_min": [0.4, 0.5, 0.6, 0.7, 0.8]}
CURRENT = {"post_end": 7.5, "peak_x_min": 4.0, "post_mean_max": 1.8, "post_frac_lt2_min": 0.7}
OUT = os.path.join(ROOT, "results", "finals")
I_PEAK, I_POST, I_FRAC = (cands.NAMES.index(n) for n in ("peak_x", "post_mean_x", "post_frac_lt2"))


class Recorder:
    """假的模型：把即時引擎算好的候選特徵記下來，P 一律 0（不發警報）"""

    def __init__(self):
        self.X = []

    def predict_proba(self, X):
        self.X += [np.asarray(x, float) for x in X]
        return np.c_[np.ones(len(X)), np.zeros(len(X))]


def fall_data(post_end):
    out = []
    for name in FALL_SESSIONS:
        s = load_session(name, smooth=10)
        cal = calibration(s)
        tm, mi = mi_track(s)
        cd = cands.session_candidates(s, tm, mi, cal, post=(cands.POST[0], post_end))
        out.append((s, cd["t"], cd["X"]))
    return out


def daily_data(post_end):
    rec = Recorder()
    model = {"fall_model": rec, "fall_threshold": 0.99, "k_cand": cands.K_CAND, "smooth": 10,
             "post": (cands.POST[0], post_end)}
    rows = du.read_labels(DAILY)
    r0 = next(r for r in rows if r["label"] == "empty" and r["block"] == "empty_start" and not r["bad"])
    g = du.replay(load_csv(os.path.join(DAILY, "csi.csv")), model, None, r0["t_start"])
    assert len(rec.X) == len(g["cands"])
    t0 = g["d"]["th"][0]
    hours = (g["d"]["th"][-1] - (t0 + rt.CAL_SEC)) / 3600
    return np.array([c["t"] for c in g["cands"]]), np.array(rec.X), hours


def rule(X, p):
    return (X[:, I_PEAK] >= p["peak_x_min"]) & (X[:, I_POST] <= p["post_mean_max"]) & \
           (X[:, I_FRAC] >= p["post_frac_lt2_min"])


def score(p, falls, daily):
    ev = summarize([evaluate(t[rule(X, p)], s) for s, t, X in falls])
    td, Xd, hours = daily
    n_daily = len(du.merge(td[rule(Xd, p)]))
    return {**p, "detected": ev["detected"], "falls": ev["falls"], "recall": round(ev["recall"], 3),
            "clear": f"{ev['clear_detected']}/{ev['clear_falls']}",
            "fa_per_hour_lab": round(ev["fa_per_hour"], 1), "f1": round(ev["f1"], 3),
            "daily_alarms": n_daily, "daily_per_hour": round(n_daily / hours, 1)}


def main():
    res = []
    for pe in POST_ENDS:
        print(f"觀察窗 2.5～{pe} 秒：算候選特徵…")
        falls, daily = fall_data(pe), daily_data(pe)
        for vals in itertools.product(*GRID.values()):
            res.append(score({"post_end": pe, **dict(zip(GRID, vals))}, falls, daily))
    cur = next(r for r in res if all(r[k] == v for k, v in CURRENT.items()))
    print(f"目前設定：{cur}")
    # 每個觀察窗：在「困難動作時段誤報 ≤ 目前」且「日常 0 次」的條件下，抓最多的
    picks = []
    for pe in POST_ENDS:
        ok = [r for r in res if r["post_end"] == pe and r["fa_per_hour_lab"] <= cur["fa_per_hour_lab"]
              and r["daily_alarms"] == 0]
        picks.append(max(ok, key=lambda r: (r["detected"], -r["fa_per_hour_lab"], r["post_mean_max"]))
                     if ok else None)
    # 每個觀察窗 F1 最高的（不管日常）
    best_f1 = [max((r for r in res if r["post_end"] == pe), key=lambda r: (r["f1"], -r["daily_alarms"]))
               for pe in POST_ENDS]
    json.dump({"note": "決賽補充：展場規則參數掃描，用浴室資料當參考，不是成績；最後以展場預演為準",
               "current": cur, "picks_same_fa": picks, "best_f1": best_f1, "all": res},
              open(os.path.join(OUT, "booth_tune.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for r in [cur] + [p for p in picks if p] + best_f1:
        print(r)
    print(f"→ {os.path.relpath(os.path.join(OUT, 'booth_tune.json'), ROOT)}")


if __name__ == "__main__":
    main()
