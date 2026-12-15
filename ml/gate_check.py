"""
gate_check.py — 觀察品質閘門（W2）的真實資料驗證【決賽補充實驗，非期末測試】
要在開發機跑（需要 data/raw/nb/ 與 models/rf_S01+S02_to_S03+S03b.joblib）：
  python ml/gate_check.py                 # 預設 S01 S02 S03 S03b
做三件事，結果寫到 results/finals/quality_gate_check.json（不覆蓋 results/ 其他檔案）：
  1. 門檻依據：每個 session 每秒的封包率、遺失率分布（1%、5%、50% 分位）、最長中斷
  2. 乾淨資料：S03、S03b 用凍結模型重播，開閘門 vs 不開，警報時間必須完全一樣（閘門不能改變初賽結果）
  3. 人為破壞（S03、S03b）：(a) 全段隨機刪 30% 封包 (b) 每次跌倒前後切掉 5 秒
     比較「不開閘門」與「開閘門」的警報：開閘門時，在 UNAVAILABLE 期間的警報數必須是 0
模型、門檻 0.40 都不改；這裡的數字只寫進 results/finals/quality_gate.md
"""
import json
import os
import sys

import joblib
import numpy as np

import realtime as rt
from dataset import ROOT, load_session
from events import evaluate, fmt, summarize
from prep import load_csv, segments
from quality_gate import UNAVAILABLE, QualityGate, load_config

sys.path.insert(0, os.path.join(ROOT, "tools"))
from csi_common import unwrap_us  # noqa: E402

OUT = os.path.join(ROOT, "results", "finals", "quality_gate_check.json")


def per_second(d):
    th, ids = d["th"], d["ids"]
    sec = np.floor(th - th[0]).astype(int)
    n = np.bincount(sec)
    loss = []
    for s in range(sec.max() + 1):
        i = ids[sec == s]
        if len(i) >= 2:
            dd = np.diff(i)
            dd = dd[dd > 0]
            loss.append(1 - len(dd) / dd.sum() if len(dd) else 0.0)
    loss = np.array(loss)
    pct = lambda x, q: float(np.percentile(x, q))  # noqa: E731
    return {"seconds": int(len(n)), "rate_p1": pct(n[1:-1], 1), "rate_p5": pct(n[1:-1], 5),
            "rate_median": pct(n[1:-1], 50), "loss_median": pct(loss, 50), "loss_p95": pct(loss, 95),
            "loss_p99": pct(loss, 99), "frac_sec_loss_gt_10": float((loss > 0.10).mean()),
            "frac_sec_loss_gt_25": float((loss > 0.25).mean()), "max_gap_s": float(np.diff(th).max())}


def alarms_host(d, eng, s):
    """即時版的警報（B 時鐘）→ Mac 時間，才能和標籤比"""
    a, b = segments(d["lts"], d["agc"], d["fft"])[-1]
    tb = unwrap_us(d["lts"][a:b]) / 1e6
    c1, c0 = np.polyfit(tb, d["th"][a:b], 1)
    last = eng.seg
    al = np.array([c1 * c + c0 for sg, c, p, x in eng.all_cands if sg == last and x])
    return al, c1, c0


def run(d, model, s, t_from, gate):
    g = QualityGate(load_config()) if gate else None
    d2, eng = rt.replay(None, model, t_from=t_from, gate=g, d=d)
    al, c1, c0 = alarms_host(d2, eng, s)
    ev = evaluate(al, s)
    unav = [now for now, st in g.history if st == UNAVAILABLE] if g else []
    in_unav = 0
    if g:
        hist = np.array([now for now, _ in g.history])
        st = np.array([x for _, x in g.history])
        for t in al:
            j = np.searchsorted(hist, t) - 1
            in_unav += int(j >= 0 and st[j] == UNAVAILABLE)
    return {"alarms": [round(float(x), 2) for x in al], "event": ev, "alarms_in_unavailable": in_unav,
            "suppressed": len(eng.suppressed) if g else 0,
            "summary": g.summary() if g else None, "unavailable_s": len(unav)}


def main():
    names = sys.argv[1:] or ["S01", "S02", "S03", "S03b"]
    model = joblib.load(os.path.join(ROOT, "models", "rf_S01+S02_to_S03+S03b.joblib"))
    out = {"note": "決賽補充實驗，非期末測試；模型與門檻 0.40 未改", "config": load_config(), "sessions": {}}
    rng = np.random.default_rng(0)
    for name in names:
        s = load_session(name, smooth=int(model["smooth"]))
        src = os.path.join(ROOT, s.meta["source"], "csi.csv")
        d = load_csv(src)
        rec = {"per_second": per_second(d)}
        print(f"\n=== {name} ===\n   每秒：{rec['per_second']}")
        if name in ("S03", "S03b"):
            r0 = next(r for r in s.rows if r["label"] == "empty" and not r["bad"])
            t_from = r0["t_start"]
            base = run(d, model, s, t_from, gate=False)
            gated = run(d, model, s, t_from, gate=True)
            same = base["alarms"] == gated["alarms"]
            print(f"   乾淨：不開閘門 {fmt(summarize([base['event']]))}｜開閘門 {fmt(summarize([gated['event']]))}"
                  f"｜警報完全一樣：{same}｜狀態比例 {gated['summary']}")
            rec["clean"] = {"no_gate": base, "gate": gated, "identical": same}
            keep = rng.random(len(d["th"])) >= 0.30
            drop = {k: (v[keep] if isinstance(v, np.ndarray) and len(v) == len(keep) else v) for k, v in d.items()}
            falls = [f["peak"] for f in s.falls]
            keep2 = np.ones(len(d["th"]), bool)
            for f in falls:
                keep2 &= ~((d["th"] > f - 2.5) & (d["th"] < f + 2.5))
            cut = {k: (v[keep2] if isinstance(v, np.ndarray) and len(v) == len(keep2) else v) for k, v in d.items()}
            for tag, dd in (("drop30", drop), ("cut5_at_falls", cut)):
                r_no = run(dd, model, s, t_from, gate=False)
                r_g = run(dd, model, s, t_from, gate=True)
                print(f"   {tag}：不開閘門 {fmt(summarize([r_no['event']]))}｜開閘門 {fmt(summarize([r_g['event']]))}"
                      f"｜UNAVAILABLE 期間的警報 {r_g['alarms_in_unavailable']}｜擋下 {r_g['suppressed']} 次")
                rec[tag] = {"no_gate": r_no, "gate": r_g}
        out["sessions"][name] = rec
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    print(f"\n→ {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
