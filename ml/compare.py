"""
compare.py — 把規則版、RF、CNN 同一種切法的結果放在一起（報告、簡報用）
用法：
  python ml/compare.py S01_loso            # 讀 results/{rule_baseline,rf,cnn}/S01_loso.json
  python ml/compare.py S01_to_S02
輸出：終端機印表格（可直接貼進 progress.md）；圖存 results/compare_<名稱>.png
"""
import json
import os
import sys

import numpy as np

from dataset import CLASSES, ROOT


def load(name):
    out = {}
    p = os.path.join(ROOT, "results", "rule_baseline", f"{name}.json")
    if os.path.exists(p):
        r = json.load(open(p, encoding="utf-8"))["result"]
        out["規則 A 只看尖峰"] = {"event": r["A"]["test"]}
        out["規則 B 尖峰→不動"] = {"event": r["B"]["test"]}
    for key, label in (("rf", "RF"), ("cnn", "1D-CNN")):
        p = os.path.join(ROOT, "results", key, f"{name}.json")
        if os.path.exists(p):
            r = json.load(open(p, encoding="utf-8"))
            out[f"{label} 2 秒視窗+狀態機"] = {"event": r["event_from_windows"]}
            out[f"{label} 兩段式"] = {"event": r["event"], "window": r["window"], "curve": r["curve"]}
    return out


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "S01_loso"
    res = load(name)
    if not res:
        sys.exit(f"找不到 {name} 的結果，先跑 rule_baseline.py / train_rf.py / train_cnn.py")
    print(f"### 跌倒警報（事件層級）：{name}")
    print("| 方法 | 抓到跌倒 | 清楚的跌倒 | 誤報（次/小時） | F1 |")
    print("|---|---|---|---|---|")
    for k, v in res.items():
        e = v["event"]
        print(f"| {k} | {e['detected']}/{e['falls']}（{e['recall']:.0%}） | {e['clear_detected']}/{e['clear_falls']} | "
              f"{e['fa_per_hour']:.1f} | {e['f1']:.2f} |")
    act = {k.split(" ")[0]: v["window"] for k, v in res.items() if "window" in v}
    if act:
        print(f"\n### 活動狀態（視窗層級，各類 F1）：{name}")
        print("| 模型 | " + " | ".join(CLASSES) + " | macro F1 |")
        print("|---|" + "---|" * (len(CLASSES) + 1))
        for k, w in act.items():
            print(f"| {k} | " + " | ".join(f"{w['per_class'][c]['f1']:.2f}" for c in CLASSES) + f" | {w['macro_f1']:.2f} |")
    plot(res, act, name)


def plot(res, act, name):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.2))
    ax = axes[0]
    style = {"規則 A 只看尖峰": ("s", "#e76f51"), "規則 B 尖峰→不動": ("D", "#6c757d"),
             "RF 2 秒視窗+狀態機": ("v", "#a8dadc"), "RF 兩段式": ("^", "#2a9d8f"),
             "1D-CNN 2 秒視窗+狀態機": ("v", "#e9c46a"), "1D-CNN 兩段式": ("o", "#264653")}
    for k, v in res.items():
        mk, col = style.get(k, ("o", "k"))
        if "curve" in v:
            cv = v["curve"]
            ax.plot([c["fa_per_hour"] for c in cv], [c["recall"] for c in cv], "-", color=col, lw=1, alpha=0.6)
        e = v["event"]
        ax.plot(e["fa_per_hour"], e["recall"], mk, color=col, ms=10, mec="k", label=k)
    ax.set_xscale("symlog", linthresh=1)
    ax.set_xlabel("誤報（次/小時，平常時間）")
    ax.set_ylabel("跌倒召回率")
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="upper left")
    ax.set_title("跌倒警報（點 = 用訓練資料選的門檻；線 = 掃門檻）")
    ax = axes[1]
    if act:
        w = 0.8 / len(act)
        for i, (k, m) in enumerate(act.items()):
            vals = [m["per_class"][c]["f1"] for c in CLASSES] + [m["macro_f1"]]
            ax.bar(np.arange(len(vals)) + i * w, vals, w, label=k,
                   color=["#2a9d8f", "#264653", "#e9c46a"][i % 3])
        ax.set_xticks(np.arange(len(CLASSES) + 1) + w * (len(act) - 1) / 2, CLASSES + ["macro"])
        ax.set_ylim(0, 1)
        ax.set_ylabel("F1")
        ax.legend(fontsize=8)
        ax.set_title("活動狀態（2 秒視窗，5 類）")
    fig.suptitle(f"方法比較｜{name}")
    fig.tight_layout()
    out = os.path.join(ROOT, "results", f"compare_{name}.png")
    fig.savefig(out, dpi=110)
    print(f"\n圖存到 {os.path.relpath(out, ROOT)}")


if __name__ == "__main__":
    main()
