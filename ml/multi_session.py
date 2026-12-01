"""
multi_session.py — 多個 session 一起用：合併留一人 + 學習曲線（模型架構不變，只換訓練資料的組合）
比喻：只在晴天練過開車的人，第一次遇到下雨就手忙腳亂；晴天、雨天都練過，換一天才不會慌。
     這支程式回答：「把另一天的資料也拿來訓練」有沒有幫助？

每次拿掉一個受試者 P（所有 session 裡這個人的資料訓練時都不看），在 P 出現過的每個 session T 上比較：
  同一天  ：只用 T 裡其他人的資料訓練（= 原本的單一 session 留一人）
  另一天  ：只用另一個 session 裡（不是 P 的）人訓練（跨天，而且沒看過這個人）
  兩天合併：兩個 session 裡（不是 P 的）人一起訓練（= 合併留一人）
受試者用代號對齊（同一個人在不同 session 用同一個代號）；只出現在一個 session 的人，只在那個 session 測。
方法：規則 B（尖峰 → 不動）、RF 兩段式（跌倒警報）、RF 5 類（活動狀態）。
所有門檻都只用訓練資料選（規則 B 掃門檻；RF 在訓練資料內部再留一組），測試資料不參與任何選擇。

用法：python ml/multi_session.py S01 S02        → results/multi/S01+S02.json、.png
"""
import json
import os
import sys
import time

import numpy as np

import rule_baseline as rb
from dataset import CLASSES, ROOT, load_session
from events import summarize
from train_rf import (SMOOTH, Prepared, _cand_table, _fit_fall, fall_events, new_model, pick_threshold, proba5,
                      window_metrics)

OUT = os.path.join(ROOT, "results", "multi")
CONDS = ("同一天", "另一天", "兩天合併")


def train_sessions(cond, test_name, names):
    if cond == "同一天":
        return [test_name]
    if cond == "另一天":
        return [n for n in names if n != test_name]
    return list(names)


def run_rule(Ps, names, subjects):
    """規則 B：訓練資料掃門檻（沒人基準 = 訓練 session 沒人時的中位數），測試那個人"""
    out = {c: {n: [] for n in names} for c in CONDS}
    params = {c: {} for c in CONDS}
    for subj in subjects:
        others = set(subjects) - {subj}
        for cond in CONDS:
            done = {}
            for T in names:
                if subj not in Ps[T].s.meta["subjects"]:
                    continue
                tr = tuple(train_sessions(cond, T, names))
                if tr not in done:
                    items = [rb.Item(Ps[n].s, others) for n in tr]
                    base = rb.empty_level([Ps[n].s for n in tr])
                    done[tr], _ = rb.tune(items, base, "B")
                best = done[tr]
                params[cond][f"{T}/{subj}"] = {"hi_x": best["hi_x"], "lo_x": best["lo_x"]}
                out[cond][T].append(rb.Item(Ps[T].s, {subj}).run(best["t_hi"], best["t_lo"]))
    return out, params


def run_rf_falls(Ps, names, subjects):
    """RF 兩段式：候選表裡 gid = session/受試者；訓練 = 指定 session 裡「不是這個人」的候選（含沒人時段的候選）"""
    plist = [Ps[n] for n in names]
    T = _cand_table(plist)
    sess = np.array([g.split("/", 1)[0] for g in T["gid"]])
    out = {c: {n: [] for n in names} for c in CONDS}
    thrs = {c: {n: [] for n in names} for c in CONDS}
    for subj in subjects:
        for cond in CONDS:
            done = {}
            for Tn in names:
                if subj not in Ps[Tn].s.meta["subjects"]:
                    continue
                tr_s = tuple(train_sessions(cond, Tn, names))
                if tr_s not in done:
                    m = np.isin(sess, tr_s) & (T["subj"] != subj)
                    sub = {k: v[m] for k, v in T.items()}
                    thr = pick_threshold(plist, sub)
                    ok = sub["y"] >= 0
                    done[tr_s] = (_fit_fall(sub["X"][ok], sub["y"][ok]), thr)
                model, thr = done[tr_s]
                te = T["gid"] == f"{Tn}/{subj}"
                P = plist[names.index(Tn)]
                out[cond][Tn].append((P, T["t"][te], model.predict_proba(T["X"][te])[:, 1], {subj}))
                thrs[cond][Tn].append(thr)
    return out, thrs


def run_rf_windows(Ps, names, subjects):
    """RF 5 類：和 train_rf 的留一人一樣，用 loso_groups 分組（沒人的視窗切段分給各折）"""
    G = {n: Ps[n].loso_groups() for n in names}
    out = {c: {n: ([], []) for n in names} for c in CONDS}
    for subj in subjects:
        for cond in CONDS:
            done = {}
            for Tn in names:
                if subj not in Ps[Tn].s.meta["subjects"]:
                    continue
                tr_s = tuple(train_sessions(cond, Tn, names))
                if tr_s not in done:
                    X, y = [], []
                    for n in tr_s:
                        P, g = Ps[n], G[n]
                        tr, am = (g != "") & (g != subj), P.A["subject"] != subj
                        X += [P.X[tr], P.XA[am]]
                        y += [P.W["y"][tr], P.A["y"][am]]
                    done[tr_s] = new_model().fit(np.vstack(X), np.concatenate(y))
                P, g = Ps[Tn], G[Tn]
                te = g == subj
                out[cond][Tn][0].append(P.W["y"][te])
                out[cond][Tn][1].append(proba5(done[tr_s], P.X[te]))
    return out


def main():
    names = sys.argv[1:] or ["S01", "S02"]
    t0 = time.time()
    print("讀資料、算特徵…")
    Ps = {n: Prepared(load_session(n, smooth=SMOOTH), context=False) for n in names}
    subjects = sorted(set.union(*[set(P.s.meta["subjects"]) for P in Ps.values()]))
    print(f"   sessions {names}｜受試者 {subjects}：" + "、".join(
        f"{p} 在 {'+'.join(n for n in names if p in Ps[n].s.meta['subjects'])}" for p in subjects))

    print("規則 B…")
    rule, rule_params = run_rule(Ps, names, subjects)
    print("RF 兩段式…")
    falls, thrs = run_rf_falls(Ps, names, subjects)
    print("RF 5 類…")
    wins = run_rf_windows(Ps, names, subjects)

    import dataset
    res = {"meta": {"sessions": names, "subjects": subjects, "smooth": SMOOTH, "calib_mi": dataset.CALIB_MI}, "rule_params": rule_params,
           "rf_thresholds": thrs}
    rows = []
    for cond in CONDS:
        res[cond] = {}
        for Tn in names + ["全部"]:
            Ts = names if Tn == "全部" else [Tn]
            r_rule = summarize([r for n in Ts for r in rule[cond][n]])
            items = [it for n in Ts for it in falls[cond][n]]
            ts = [th for n in Ts for th in thrs[cond][n]]
            r_rf = fall_events(items, None, ts)
            y = np.concatenate([a for n in Ts for a in wins[cond][n][0]])
            p = np.vstack([a for n in Ts for a in wins[cond][n][1]])
            wm = window_metrics(y, p)
            res[cond][Tn] = {"rule_B": {k: v for k, v in r_rule.items() if k != "fa_where"},
                             "rf_fall": {k: v for k, v in r_rf.items() if k != "fa_where"},
                             "rf_window": wm}
            rows.append((cond, Tn, r_rule, r_rf, wm))

    print(f"\n### 合併留一人 + 學習曲線：{'+'.join(names)}（測試的人訓練時都沒看過）")
    print("| 訓練資料 | 測試 | 規則 B 跌倒 | RF 兩段式 跌倒 | RF 活動 macro F1 |")
    print("|---|---|---|---|---|")
    for cond, Tn, a, b, wm in rows:
        f = lambda m: f"{m['detected']}/{m['falls']}、{m['fa_per_hour']:.1f} 次/時、F1 {m['f1']:.2f}"
        print(f"| {cond} | {Tn} | {f(a)} | {f(b)} | {wm['macro_f1']:.2f} |")
    print("\n各類 F1（全部）：")
    for cond in CONDS:
        pc = res[cond]["全部"]["rf_window"]["per_class"]
        print(f"   {cond:<6}" + "  ".join(f"{c} {pc[c]['f1']:.2f}" for c in CLASSES))

    os.makedirs(OUT, exist_ok=True)
    import dataset
    fn = os.path.join(OUT, "+".join(names) + ("" if dataset.CALIB_MI == "quiet" else f"_calib-{dataset.CALIB_MI}"))
    json.dump(res, open(fn + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    plot(res, names, fn + ".png")
    print(f"\n結果存到 {os.path.relpath(fn, ROOT)}.json / .png（{time.time() - t0:.0f} 秒）")


def plot(res, names, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    cols = {"同一天": "#a8dadc", "另一天": "#e76f51", "兩天合併": "#2a9d8f"}
    panels = [("規則 B：跌倒 F1", lambda r: r["rule_B"]["f1"]), ("RF 兩段式：跌倒 F1", lambda r: r["rf_fall"]["f1"]),
              ("RF 兩段式：跌倒召回率", lambda r: r["rf_fall"]["recall"]),
              ("RF：活動 macro F1", lambda r: r["rf_window"]["macro_f1"])]
    fig, axes = plt.subplots(1, len(panels), figsize=(16, 4.4))
    groups = names + ["全部"]
    w = 0.26
    for ax, (title, get) in zip(axes, panels):
        for i, cond in enumerate(CONDS):
            vals = [get(res[cond][g]) for g in groups]
            bars = ax.bar(np.arange(len(groups)) + (i - 1) * w, vals, w, color=cols[cond], label=cond)
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v + 0.01, f"{v:.2f}", ha="center", fontsize=7)
        ax.set_xticks(np.arange(len(groups)), [f"測 {g}" for g in groups])
        ax.set_ylim(0, 1.05)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.3)
    axes[0].legend(fontsize=8, loc="upper left")
    fig.suptitle(f"訓練資料的組合（測試的人都沒看過）｜{'+'.join(names)}")
    fig.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    main()
