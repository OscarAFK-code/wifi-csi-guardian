"""
train_cnn.py — 1D-CNN（PyTorch，Mac 用 mps），和 train_rf.py 同樣兩個任務、同樣的評估：
  (A) 活動狀態：2 秒視窗分 5 類
  (B) 跌倒警報：兩段式——候選（candidates.py，和 RF 一樣）→ CNN 直接看尖峰前 4 秒～後 7.5 秒的原始訊號
用法：
  python ml/train_cnn.py --train S01 --loso            # 留一人
  python ml/train_cnn.py --train S01 --test S02        # 跨 session（主要結果）
  --seeds 3：每個模型用 3 個亂數種子各訓練一次、機率取平均（資料少，單一模型結果會跳）
(B) 的門檻和 RF 一樣：只用訓練資料內部的留一人選。
結果存 results/cnn/<名稱>.json、.png；跨 session 時模型存 models/cnn_<名稱>.pt（不進 git）
"""
import argparse
import json
import os
import time

import numpy as np
import torch

import candidates as cands
import cnn
from dataset import CLASSES, C, ROOT, calibration, fall_aug_starts, load_session, loso_groups, make_windows, mi_track
from events import alarms_from_probs, evaluate, fmt, summarize
from train_rf import SMOOTH, THRESHOLDS, P_FALL, fall_events, window_metrics

OUT = os.path.join(ROOT, "results", "cnn")
POS_OFFSETS = (-1.2, -0.6, 0.0, 0.6, 1.2)   # (B) 訓練用：每次跌倒在尖峰前後多切 5 個正樣本


class Prep:
    def __init__(self, s, input_a, input_b):
        self.s, sess = s, s.meta["session"]
        self.cal = calibration(s)
        tm, mi = mi_track(s, 0.5)
        W = make_windows(s, keep_unlabeled=True)
        self.W = {k: v[~self.cal.overlaps(W["tc"])] for k, v in W.items()}
        self.XW = cnn.window_inputs(s, self.W["start"], self.cal, input_a)
        have = set(self.W["start"].tolist())
        A = make_windows(s, starts=[st for st in fall_aug_starts(s) if st not in have])
        self.A = {k: v[~self.cal.overlaps(A["tc"])] for k, v in A.items()}
        self.XA = cnn.window_inputs(s, self.A["start"], self.cal, input_a)
        self.cd = cands.session_candidates(s, tm, mi, self.cal)
        self.cd_gid = np.array([f"{sess}/{o}" for o in self.cd["owner"]])
        self.XB = cnn.segment_inputs(s, self.cd["t"], self.cal, input_b)
        pt = [f["peak"] + o for f in s.falls for o in POS_OFFSETS]
        self.pos_gid = np.array([f"{sess}/{f['subject']}" for f in s.falls for _ in POS_OFFSETS])
        self.XBp = cnn.segment_inputs(s, pt, self.cal, input_b)


# ---------------- (A) 視窗 ----------------
def run_windows(preps, test, loso, seeds):
    wins, ev_items = [], []
    if loso:
        P = preps[0]
        g = loso_groups(P.W, P.s.meta["subjects"])
        p_all = np.zeros((len(P.XW), len(CLASSES)), np.float32)
        for subj in P.s.meta["subjects"]:
            tr, am = (g != "") & (g != subj), P.A["subject"] != subj
            X = np.concatenate([P.XW[tr], P.XA[am]])
            y = np.r_[P.W["y"][tr], P.A["y"][am]]
            models = cnn.fit_ensemble("A", X, y, seeds)
            pm = (g == subj) | (P.W["owner"] == subj)
            p_all[pm] = cnn.predict(models, P.XW[pm], "A")
            ev_items.append((P, p_all, P.W["owner"] == subj, {subj}))
        wins = [(P.W["y"][g != ""], p_all[g != ""])]
        models = None
    else:
        X = np.concatenate([np.concatenate([P.XW[P.W["y"] >= 0], P.XA]) for P in preps])
        y = np.concatenate([np.r_[P.W["y"][P.W["y"] >= 0], P.A["y"]] for P in preps])
        models = cnn.fit_ensemble("A", X, y, seeds)
        for P in test:
            p = cnn.predict(models, P.XW, "A")
            lab = P.W["y"] >= 0
            wins.append((P.W["y"][lab], p[lab]))
            ev_items.append((P, p, np.ones(len(p), bool), None))
    wm = window_metrics(np.concatenate([w[0] for w in wins]), np.vstack([w[1] for w in wins]))
    ev = summarize([evaluate(alarms_from_probs(P.W["tc"][m], p[m], P_FALL), P.s, sj) for P, p, m, sj in ev_items])
    return wm, ev, models


# ---------------- (B) 兩段式跌倒 ----------------
def fall_train_set(preps, exclude):
    """訓練資料：候選（排除 exclude 這些「session/受試者」、排除不確定的）+ 加切的正樣本"""
    X, y = [], []
    for P in preps:
        m = ~np.isin(P.cd_gid, exclude) & (P.cd["y"] >= 0)
        mp = ~np.isin(P.pos_gid, exclude)
        X += [P.XB[m], P.XBp[mp]]
        y += [P.cd["y"][m], np.ones(int(mp.sum()), int)]
    return np.concatenate(X), np.concatenate(y)


def fall_predict_groups(preps, exclude, groups, seeds):
    """每個 group 輪流：拿掉它（和 exclude）訓練 → 預測它的候選。回傳評估用 items"""
    items = []
    for q in groups:
        models = cnn.fit_ensemble("B", *fall_train_set(preps, list(exclude) + [q]), seeds)
        for P in preps:
            m = P.cd_gid == q
            if m.any():
                items.append((P, P.cd["t"][m], cnn.predict(models, P.XB[m], "B"), {q.split("/", 1)[1]}))
    return items


def pick_threshold(preps, exclude, seeds):
    """只用訓練資料：訓練資料裡的受試者互相做留一人，選事件 F1 最高的門檻（一樣高選低的）"""
    groups = sorted({g for P in preps for g in P.cd_gid if not g.endswith("/")} - set(exclude))
    if len(groups) < 2:
        return P_FALL
    items = fall_predict_groups(preps, exclude, groups, seeds)
    return float(max(THRESHOLDS, key=lambda thr: (round(fall_events(items, thr)["f1"], 6), -thr)))


def run_falls(preps, test, loso, seeds):
    items, thrs = [], []
    if loso:
        P = preps[0]
        sess = P.s.meta["session"]
        for subj in P.s.meta["subjects"]:
            g = f"{sess}/{subj}"
            thrs.append(pick_threshold(preps, [g], seeds))
            models = cnn.fit_ensemble("B", *fall_train_set(preps, [g]), seeds)
            m = P.cd_gid == g
            items.append((P, P.cd["t"][m], cnn.predict(models, P.XB[m], "B"), {subj}))
        models = None
    else:
        thr = pick_threshold(preps, [], seeds)
        models = cnn.fit_ensemble("B", *fall_train_set(preps, []), seeds)
        for P in test:
            items.append((P, P.cd["t"], cnn.predict(models, P.XB, "B"), None))
            thrs.append(thr)
    return items, thrs, models


def main():
    ap = argparse.ArgumentParser(description="1D-CNN：(A) 5 類活動辨識 (B) 兩段式跌倒警報")
    ap.add_argument("--train", nargs="+", required=True)
    ap.add_argument("--test", nargs="*", default=[])
    ap.add_argument("--loso", action="store_true")
    ap.add_argument("--seeds", type=int, default=3, help="每個模型訓練幾次（不同亂數種子）取平均")
    ap.add_argument("--input-a", choices=cnn.INPUTS, default=cnn.DEFAULT_A,
                    help="(A) 的輸入：raw = 114 個子載波、raw+mi = 再加動作指數通道、mi = 只有動作指數")
    ap.add_argument("--input-b", choices=cnn.INPUTS, default=cnn.DEFAULT_B, help="(B) 的輸入，同上")
    args = ap.parse_args()
    if not args.loso and not args.test:
        ap.error("要給 --test 或 --loso")
    if args.loso and len(args.train) != 1:
        ap.error("--loso 只能搭配一個 --train session")
    seeds = list(range(args.seeds))
    t0 = time.time()
    print(f"讀資料、切輸入…（裝置：{cnn.DEV}）")
    preps = [Prep(load_session(n, smooth=SMOOTH), args.input_a, args.input_b) for n in args.train]
    test = [Prep(load_session(n, smooth=SMOOTH), args.input_a, args.input_b) for n in args.test]
    for P in preps + test:
        print(f"   {P.s.name}：(A) 視窗 {len(P.XW)}（有標籤 {int(np.sum(P.W['y'] >= 0))}）+ 跌倒加密 {len(P.XA)}，"
              f"輸入 {P.XW.shape[1:]}｜(B) 候選 {len(P.XB)} + 正樣本加切 {len(P.XBp)}，輸入 {P.XB.shape[1:]}")
        print(f"      輸入數值範圍（沒人時應該接近 0）：std {P.XW.std():.2f}、"
              f"empty 視窗 std {P.XW[P.W['y'] == C['empty']].std():.2f}")

    print("訓練 (A)…")
    wm, ev_win, models_a = run_windows(preps, test, args.loso, seeds)
    print(f"   完成（{time.time() - t0:.0f} 秒）。訓練 (B)…")
    items, thrs, models_b = run_falls(preps, test, args.loso, seeds)
    print(f"   完成（{time.time() - t0:.0f} 秒）")
    ev = fall_events(items, None, thrs)
    curve = []
    for thr in THRESHOLDS:
        e = fall_events(items, thr)
        curve.append({"p_fall": float(thr), "recall": e["recall"], "fa_per_hour": e["fa_per_hour"], "f1": e["f1"]})

    tag = "+".join(P.s.meta["session"] for P in preps)
    if (args.input_a, args.input_b) != (cnn.DEFAULT_A, cnn.DEFAULT_B):
        tag += f"_A-{args.input_a}_B-{args.input_b}".replace("+", "")
    if args.loso:
        name, mode = f"{tag}_loso", "留一人"
    else:
        name, mode = f"{tag}_to_{'+'.join(P.s.meta['session'] for P in test)}", "跨 session"
        os.makedirs(os.path.join(ROOT, "models"), exist_ok=True)
        torch.save({"window_models": [m.state_dict() for m in models_a],
                    "fall_models": [m.state_dict() for m in models_b], "fall_threshold": thrs[0],
                    "k_cand": cands.K_CAND, "smooth": SMOOTH, "scale": cnn.SCALE, "classes": CLASSES,
                    "input_a": args.input_a, "input_b": args.input_b,
                    "hp": cnn.HP}, os.path.join(ROOT, "models", f"cnn_{name}.pt"))

    print(f"\n=== 1D-CNN｜{mode}：{name}（{len(seeds)} 個種子平均）===")
    print(f"(A) 活動狀態，視窗層級（{wm['n']} 個）：正確率 {wm['accuracy']:.1%}，macro F1 {wm['macro_f1']:.2f}")
    print(f"   {'類別':<8}{'precision':>10}{'recall':>8}{'F1':>7}{'個數':>7}")
    for c, v in wm["per_class"].items():
        print(f"   {c:<8}{v['precision']:10.2f}{v['recall']:8.2f}{v['f1']:7.2f}{v['support']:7d}")
    print("   混淆矩陣（列 = 真的，欄 = 預測）：" + "  ".join(f"{c[:5]:>5}" for c in CLASSES))
    for c, row in zip(CLASSES, wm["confusion"]):
        print(f"   {c:<8}" + "".join(f"{v:7d}" for v in row))
    print(f"   （拿 (A) 直接做跌倒警報：{fmt(ev_win)}）")
    print(f"(B) 跌倒警報，事件層級（門檻用訓練資料選：{'、'.join(f'{t:.2f}' for t in thrs)}）：")
    print(f"   {fmt(ev)}")
    if ev["missed"]:
        print(f"   漏掉：{'、'.join(ev['missed'])}")
    if ev["fa_where"]:
        print(f"   誤報發生在：{'、'.join(f'{k} {v} 次' for k, v in ev['fa_where'].items())}")
    others = load_others(args)
    for k, r in others.items():
        print(f"   對照 {k}：{fmt(r)}")
    print("   門檻曲線：" + "｜".join(f"≥{c['p_fall']:.2f} {c['recall']:.0%}/{c['fa_per_hour']:.0f}"
                                  for c in curve if c["p_fall"] in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7)) + "（召回率/每小時誤報）")

    os.makedirs(OUT, exist_ok=True)
    res = {"meta": {"mode": mode, "train": args.train, "test": args.test, "loso": args.loso, "seeds": len(seeds),
                    "input_a": args.input_a, "input_b": args.input_b,
                    "device": str(cnn.DEV), "hp": cnn.HP, "smooth": SMOOTH, "k_cand": cands.K_CAND,
                    "fall_thresholds": thrs, "seconds": round(time.time() - t0)},
           "window": wm, "event_from_windows": ev_win, "event": ev, "curve": curve}
    with open(os.path.join(OUT, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    plot(res, others, os.path.join(OUT, f"{name}.png"), f"{mode}：{name}")
    print(f"\n結果存到 {os.path.relpath(os.path.join(OUT, name), ROOT)}.json / .png（共 {time.time() - t0:.0f} 秒）")


def load_others(args):
    """同樣切法的規則版、RF 結果（對照用）"""
    t = "+".join(args.train)
    fn = f"{t}_loso.json" if args.loso else f"{t}_to_{'+'.join(args.test)}.json"
    out = {}
    p = os.path.join(ROOT, "results", "rule_baseline", fn)
    if os.path.exists(p):
        out["規則 B"] = json.load(open(p, encoding="utf-8"))["result"]["B"]["test"]
    p = os.path.join(ROOT, "results", "rf", fn)
    if os.path.exists(p):
        out["RF 兩段式"] = json.load(open(p, encoding="utf-8"))["event"]
    return out


def plot(res, others, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))
    cm = np.array(res["window"]["confusion"], float)
    cmn = cm / np.maximum(cm.sum(axis=1, keepdims=True), 1)
    ax = axes[0]
    ax.imshow(cmn, cmap="Blues", vmin=0, vmax=1)
    for i in range(len(CLASSES)):
        for j in range(len(CLASSES)):
            ax.text(j, i, f"{cmn[i, j]:.0%}\n({int(cm[i, j])})", ha="center", va="center", fontsize=8,
                    color="white" if cmn[i, j] > 0.6 else "black")
    ax.set_xticks(range(len(CLASSES)), CLASSES)
    ax.set_yticks(range(len(CLASSES)), CLASSES)
    ax.set_xlabel("預測")
    ax.set_ylabel("真的")
    ax.set_title(f"(A) 活動狀態，視窗層級（macro F1 {res['window']['macro_f1']:.2f}）")
    ax = axes[1]
    cv = res["curve"]
    ax.plot([c["fa_per_hour"] for c in cv], [c["recall"] for c in cv], "o-", color="#264653", ms=3,
            label="(B) CNN 兩段式（掃門檻，只是畫曲線）")
    e = res["event"]
    ax.plot(e["fa_per_hour"], e["recall"], "o", color="#264653", ms=10, mec="k", label="(B) CNN：用訓練資料選的門檻")
    ew = res["event_from_windows"]
    ax.plot(ew["fa_per_hour"], ew["recall"], "s", color="#e9c46a", ms=9, mec="k", label="(A) CNN 2 秒視窗 + 狀態機")
    style = {"規則 B": ("D", "#6c757d"), "RF 兩段式": ("^", "#2a9d8f")}
    for k, r in others.items():
        mk, col = style[k]
        ax.plot(r["fa_per_hour"], r["recall"], mk, color=col, ms=9, mec="k", label=f"{k}（同樣切法）")
    ax.set_xscale("symlog", linthresh=1)
    ax.set_xlabel("誤報（次/小時，平常時間）")
    ax.set_ylabel("跌倒召回率")
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="upper left")
    ax.set_title("跌倒警報，事件層級")
    fig.suptitle(f"1D-CNN｜{title}")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


if __name__ == "__main__":
    main()
