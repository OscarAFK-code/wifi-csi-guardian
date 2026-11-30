"""
rule_baseline.py — 規則版跌倒偵測（對照組，不用機器學習）：動作指數 + 門檻
  規則 A「只看尖峰」：動作指數衝過 T_hi → 警報
  規則 B「尖峰 → 不動」：衝過 T_hi 之後，第 DELAY 秒起的 DUR 秒內，八成時間動作指數 < T_lo → 警報
        （跌倒的人倒下後會躺著不動；快速坐下、蹲下、彎腰的人很快又會動）
兩個門檻用「訓練資料」自動調（找事件 F1 最高的組合），再拿去測「測試資料」。

用法：
  python ml/rule_baseline.py --train S01 --test S02    # 跨 session（主要結果）：S01 調、S02 測
  python ml/rule_baseline.py --train S01 --loso        # 同一個 session「留一人」：調 2 個人、測第 3 個人，輪 3 次
  python ml/rule_baseline.py --train S01               # 同一份資料調、同一份測（最樂觀，只當參考）
結果存在 results/rule_baseline/
"""
import argparse
import json
import os

import numpy as np

from dataset import C, FS, ROOT, load_session, mi_track
from events import MATCH, MERGE, evaluate, fmt, summarize

SMOOTH = 10           # 因果移動平均 10 點（0.1 秒）。S01 實驗：活動/沒人 2.1 → 3.4 倍；跌倒 vs 困難負樣本分不開（AUC 0.54），平滑幫不了
MI_WIN = 0.5          # 動作指數看最近 0.5 秒
DELAY, DUR = 2.5, 5.0  # 衝過門檻後等 2.5 秒（倒下後的餘波），再看 5 秒有沒有不動
STILL_FRAC = 0.8      # 5 秒內八成時間 < T_lo 才算「不動」
OUT = os.path.join(ROOT, "results", "rule_baseline")
# 15 秒內的重複警報合併成一次：在 events.evaluate() 裡做（MERGE），所有模型共用


def detect(tm, mi, t_hi, t_lo=None):
    """回傳每次警報的「事件時間」（動作指數往上衝過 t_hi 的時刻）。
    t_lo=None → 規則 A；有值 → 規則 B。規則 B 只用事件後 DELAY+DUR 秒內的資料，
    即時系統可以照做，警報會在事件後約 7.5 秒發出。"""
    up = np.where((mi[1:] >= t_hi) & (mi[:-1] < t_hi))[0] + 1
    c = tm[up]
    if t_lo is None:
        return c
    keep = []
    for t in c:
        a, b = np.searchsorted(tm, [t + DELAY, t + DELAY + DUR])
        if b - a >= 0.9 * DUR * 10 and np.mean(mi[a:b] < t_lo) >= STILL_FRAC:
            keep.append(t)
    return np.array(keep)


class Item:
    """一份評估資料：一個 session（可只取部分受試者）+ 它的動作指數"""
    def __init__(self, s, subjects=None):
        self.s, self.subjects = s, subjects
        self.tm, self.mi = mi_track(s, MI_WIN)

    def run(self, t_hi, t_lo=None):
        return evaluate(detect(self.tm, self.mi, t_hi, t_lo), self.s, self.subjects)


def empty_level(sessions):
    v = []
    for s in sessions:
        tm, mi = mi_track(s, MI_WIN)
        y = s.y[np.searchsorted(s.t, tm).clip(0, len(s.t) - 1)]
        v.append(mi[y == C["empty"]])
    return float(np.median(np.concatenate(v)))


def tune(items, base, rule):
    """在訓練資料上掃門檻。T_hi 用「沒人時動作指數」的倍數掃（1.5～15 倍），T_lo 同理。
    選事件 F1 最高的；一樣高就選誤報少的、再選門檻高的。回傳 (最佳參數, 掃描紀錄)"""
    his = base * np.round(np.arange(1.5, 15.01, 0.25), 2)
    los = base * np.array([0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0]) if rule == "B" else [None]
    grid = []
    for hi in his:
        for lo in los:
            m = summarize([it.run(hi, lo) for it in items])
            grid.append({"t_hi": float(hi), "t_lo": None if lo is None else float(lo),
                         "hi_x": float(hi / base), "lo_x": None if lo is None else float(lo / base),
                         "recall": m["recall"], "fa_per_hour": m["fa_per_hour"], "f1": m["f1"]})
    best = max(grid, key=lambda g: (round(g["f1"], 6), -g["fa_per_hour"], g["t_hi"]))
    return best, grid


def run_split(name, train_items, test_items, base):
    res = {}
    for rule in ("A", "B"):
        best, grid = tune(train_items, base, rule)
        tr = summarize([it.run(best["t_hi"], best["t_lo"]) for it in train_items])
        raw = [it.run(best["t_hi"], best["t_lo"]) for it in test_items]
        res[rule] = {"params": best, "train": tr, "test": summarize(raw), "test_raw": raw, "grid": grid}
    return res


def main():
    ap = argparse.ArgumentParser(description="規則版跌倒偵測：動作指數 + 門檻")
    ap.add_argument("--train", nargs="+", required=True, help="調門檻用的 session（例如 S01）")
    ap.add_argument("--test", nargs="*", default=[], help="測試用的 session（例如 S02）")
    ap.add_argument("--loso", action="store_true", help="留一人：訓練 session 裡調 2 人、測 1 人")
    args = ap.parse_args()

    train = [load_session(n, smooth=SMOOTH) for n in args.train]
    test = [load_session(n, smooth=SMOOTH) for n in args.test]
    base = empty_level(train)
    print(f"沒人時的動作指數（訓練資料中位數）：{base:.3f}｜平滑 {SMOOTH} 點、視窗 {MI_WIN} 秒")
    for s in train + test:
        print(f"   {s.name}：沒人 {empty_level([s]):.3f}，跌倒 {len(s.falls)} 次（弱 {sum(f['weak'] for f in s.falls)}）")

    os.makedirs(OUT, exist_ok=True)
    tag = "+".join(s.meta["session"] for s in train)
    if args.loso:
        if len(train) != 1:
            ap.error("--loso 只能搭配一個 --train session")
        s = train[0]
        per = {}
        for p in s.meta["subjects"]:
            others = set(s.meta["subjects"]) - {p}
            r = run_split(p, [Item(s, others)], [Item(s, {p})], base)
            per[p] = r
        mode, name = "留一人", f"{tag}_loso"
        result = {}
        for rule in ("A", "B"):
            te = summarize([x for p in per for x in per[p][rule]["test_raw"]])
            result[rule] = {"folds": {p: {"params": per[p][rule]["params"], "test": per[p][rule]["test"]}
                                      for p in per}, "test": te}
    else:
        test_items = [Item(s) for s in test] or [Item(s) for s in train]
        mode = "跨 session" if test else "同一份資料調和測（偏樂觀）"
        name = f"{tag}_to_{'+'.join(s.meta['session'] for s in test)}" if test else f"{tag}_insample"
        result = run_split(name, [Item(s) for s in train], test_items, base)

    print(f"\n=== {mode}：{name} ===")
    for rule, title in (("A", "規則 A 只看尖峰"), ("B", "規則 B 尖峰 → 不動")):
        r = result[rule]
        if args.loso:
            for p, f in r["folds"].items():
                print(f"{title}｜測 {p}（門檻 T_hi {f['params']['hi_x']:.2f} 倍"
                      + (f"、T_lo {f['params']['lo_x']:.2f} 倍" if f["params"]["lo_x"] else "") + "）")
        else:
            pr = r["params"]
            print(f"{title}｜門檻 T_hi = 沒人的 {pr['hi_x']:.2f} 倍"
                  + (f"、T_lo = {pr['lo_x']:.2f} 倍" if pr["lo_x"] else ""))
            print(f"   訓練：{fmt(r['train'])}")
        print(f"   測試：{fmt(r['test'])}")
        if r["test"]["missed"]:
            print(f"   漏掉：{'、'.join(r['test']['missed'])}")
        if r["test"]["fa_where"]:
            print(f"   誤報發生在：{'、'.join(f'{k} {v} 次' for k, v in r['test']['fa_where'].items())}")

    slim = json.loads(json.dumps(result, default=float))
    for rule in slim.values():
        rule.pop("grid", None)
        rule.pop("test_raw", None)
    meta = {"mode": mode, "train": args.train, "test": args.test, "loso": args.loso, "smooth": SMOOTH,
            "mi_win": MI_WIN, "delay": DELAY, "dur": DUR, "still_frac": STILL_FRAC, "merge": MERGE,
            "match": MATCH, "empty_level": base}
    with open(os.path.join(OUT, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "result": slim}, f, ensure_ascii=False, indent=1)
    if not args.loso:
        plot(result, os.path.join(OUT, f"{name}.png"), name)
    print(f"\n結果存到 {os.path.relpath(os.path.join(OUT, name), ROOT)}.json")


def plot(result, path, name):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(7, 5))
    for rule, col, title in (("A", "#e76f51", "規則 A 只看尖峰"), ("B", "#2a9d8f", "規則 B 尖峰 → 不動")):
        g = result[rule]["grid"]
        # 每個誤報率下能達到的最高召回率（取外框）
        pts = sorted({(round(x["fa_per_hour"], 3), x["recall"]) for x in g})
        fa = np.array([p[0] for p in pts]); rc = np.array([p[1] for p in pts])
        xs = np.unique(fa)
        ax.step(xs, [rc[fa <= x].max() for x in xs], where="post", color=col, label=f"{title}（訓練資料，掃門檻）")
        te = result[rule]["test"]
        ax.plot(te["fa_per_hour"], te["recall"], "o", color=col, ms=9, mec="k",
                label=f"{title}：選定門檻的測試結果")
    ax.set_xscale("symlog", linthresh=1)
    ax.set_xlabel("誤報（次/小時，平常時間）")
    ax.set_ylabel("跌倒召回率")
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="lower right")
    ax.set_title(f"規則版：召回率 vs 誤報（{name}）")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


if __name__ == "__main__":
    main()
