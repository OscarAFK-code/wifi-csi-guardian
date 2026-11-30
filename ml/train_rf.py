"""
train_rf.py — Random Forest（手工統計特徵），兩個任務：
  (A) 活動狀態：每個 2 秒視窗分 5 類 empty / active / still / fall / lying（給儀表板、作息報告用）
  (B) 跌倒警報：兩段式——動作指數尖峰當候選（candidates.py），RF 看尖峰前後 11 秒判斷是不是跌倒
      （S01 實驗：只用 2 秒視窗判跌倒，留一人只抓到 3/18，因為跌倒和快速坐下在 2 秒內長得一樣）
用法：
  python ml/train_rf.py --train S01 --loso              # 留一人：2 個人訓練、測沒看過的第 3 個人，輪 3 次
  python ml/train_rf.py --train S01 --test S02          # 跨 session（主要結果）
  python ml/train_rf.py --train S01 --loso --context    # (A) 多加「過去 10 秒」特徵，比較有沒有幫助
評估：(A) 視窗層級混淆矩陣、各類 F1；(B) 事件層級，和規則版同一把尺（召回率、誤報次/小時）
結果存 results/rf/<名稱>.json、.png；跨 session 時模型存 models/rf_<名稱>.joblib（不進 git）
"""
import argparse
import json
import os

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

import candidates as cands
from dataset import CLASSES, C, ROOT, calibration, fall_aug_starts, load_session, make_windows, mi_track
from events import alarms_from_probs, evaluate, fmt, summarize
from features import names, session_features

SMOOTH = 10           # 和規則版一樣：因果移動平均 10 點
TREES = 300
P_FALL = 0.5          # (A) 視窗 + 狀態機的候選門檻；(B) 的門檻用訓練資料內部留一人自動選（pick_threshold）
OUT = os.path.join(ROOT, "results", "rf")


class Prepared:
    """一個 session：(A) 所有視窗（每 0.5 秒）的特徵 + 跌倒附近加密的訓練視窗；(B) 所有候選的特徵"""

    def __init__(self, s, context):
        self.s = s
        self.cal = calibration(s)
        tm, mi = mi_track(s, 0.5)
        ctx = (tm, mi, self.cal.mi) if context else None
        W = make_windows(s, keep_unlabeled=True)
        keep = ~self.cal.overlaps(W["tc"])                    # 校正用的 20 秒不拿來訓練或評估
        self.W = {k: v[keep] for k, v in W.items()}
        self.X = session_features(s, self.W["start"], self.cal.profile, context=ctx)
        have = set(self.W["start"].tolist())
        A = make_windows(s, starts=[st for st in fall_aug_starts(s) if st not in have])
        self.A = {k: v[~self.cal.overlaps(A["tc"])] for k, v in A.items()}
        self.XA = session_features(s, self.A["start"], self.cal.profile, context=ctx)
        assert np.all(self.A["y"] == C["fall"])
        self.cd = cands.session_candidates(s, tm, mi, self.cal)

    def loso_groups(self, purge_s=1.0):
        """(A) 留一人的分組：受試者的視窗 → 那個人；沒人的視窗（開頭、結尾）切成 3 段輪流分給 3 折。
        段和段交界前後 1 秒的視窗丟掉，避免訓練和測試的視窗重疊（相鄰視窗有 1.5 秒是同一段資料）。"""
        W, subs = self.W, self.s.meta["subjects"]
        g = np.where(np.isin(W["subject"], subs) & (W["y"] >= 0), W["subject"], "").astype(object)
        for blk in ("empty_start", "empty_end"):
            m = (W["block"] == blk) & (W["y"] == C["empty"])
            if not m.any():
                continue
            tc = W["tc"][m]
            edges = np.linspace(tc.min(), tc.max() + 1e-6, len(subs) + 1)
            k = np.clip(np.searchsorted(edges, tc, side="right") - 1, 0, len(subs) - 1)
            near = np.min(np.abs(tc[:, None] - edges[None, 1:-1]), axis=1) < purge_s if len(subs) > 1 \
                else np.zeros(len(tc), bool)
            g[np.where(m)[0]] = np.where(near, "", np.array(subs, dtype=object)[k])
        return g


def new_model():
    return RandomForestClassifier(n_estimators=TREES, min_samples_leaf=2, max_features="sqrt",
                                  class_weight="balanced_subsample", n_jobs=-1, random_state=0)


def proba5(model, X):
    """model.predict_proba 的欄位順序 → 固定成 CLASSES 的 5 欄"""
    p = np.zeros((len(X), len(CLASSES)), np.float32)
    p[:, model.classes_] = model.predict_proba(X)
    return p


def window_metrics(y, p):
    pred = p.argmax(axis=1)
    pr, rc, f1, sup = precision_recall_fscore_support(y, pred, labels=range(len(CLASSES)), zero_division=0)
    return {"n": int(len(y)), "accuracy": float(np.mean(pred == y)),
            "macro_f1": float(f1_score(y, pred, labels=range(len(CLASSES)), average="macro", zero_division=0)),
            "per_class": {c: {"precision": float(pr[i]), "recall": float(rc[i]), "f1": float(f1[i]),
                              "support": int(sup[i])} for i, c in enumerate(CLASSES)},
            "confusion": confusion_matrix(y, pred, labels=range(len(CLASSES))).tolist()}


def run_windows(train, test, loso):
    """(A) 5 類視窗分類。回傳 (視窗層級結果, 用狀態機算的事件層級結果, 特徵重要度)"""
    imps, wins, ev_items = [], [], []
    if loso:
        P = train[0]
        g = P.loso_groups()
        p_all = np.zeros((len(P.X), len(CLASSES)), np.float32)
        for subj in P.s.meta["subjects"]:
            tr, am = (g != "") & (g != subj), P.A["subject"] != subj
            m = new_model().fit(np.vstack([P.X[tr], P.XA[am]]), np.r_[P.W["y"][tr], P.A["y"][am]])
            imps.append(m.feature_importances_)
            pm = (g == subj) | (P.W["owner"] == subj)
            p_all[pm] = proba5(m, P.X[pm])
            ev_items.append((P, p_all, P.W["owner"] == subj, {subj}))
        wins = [(P.W["y"][g != ""], p_all[g != ""])]
        model = None
    else:
        Xtr = np.vstack([np.vstack([P.X[P.W["y"] >= 0], P.XA]) for P in train])
        ytr = np.concatenate([np.r_[P.W["y"][P.W["y"] >= 0], P.A["y"]] for P in train])
        model = new_model().fit(Xtr, ytr)
        imps.append(model.feature_importances_)
        for P in test:
            p = proba5(model, P.X)
            lab = P.W["y"] >= 0
            wins.append((P.W["y"][lab], p[lab]))
            ev_items.append((P, p, np.ones(len(p), bool), None))
    wm = window_metrics(np.concatenate([w[0] for w in wins]), np.vstack([w[1] for w in wins]))
    ev = summarize([evaluate(alarms_from_probs(P.W["tc"][m], p[m], P_FALL), P.s, sj) for P, p, m, sj in ev_items])
    return wm, ev, np.mean(imps, axis=0), model


def _fit_fall(X, y):
    return RandomForestClassifier(n_estimators=TREES, min_samples_leaf=2, max_features="sqrt",
                                  class_weight="balanced_subsample", n_jobs=-1, random_state=0).fit(X, y)


def _cand_table(Ps):
    """把幾個 session 的候選併成一張表；gid = 「session/受試者」，留一人就是一次拿掉一個 gid"""
    rows = {"X": [], "y": [], "t": [], "gid": [], "subj": [], "pi": []}
    for k, P in enumerate(Ps):
        cd = P.cd
        rows["X"].append(cd["X"]); rows["y"].append(cd["y"]); rows["t"].append(cd["t"])
        rows["gid"].append(np.array([f"{P.s.meta['session']}/{o}" for o in cd["owner"]]))
        rows["subj"].append(cd["owner"]); rows["pi"].append(np.full(len(cd["t"]), k))
    return {k: np.concatenate(v) for k, v in rows.items()}


def _predict_groups(Ps, T, groups):
    """在表 T 上對 groups 輪流做「拿掉一組訓練、預測這一組」，回傳評估用的 items"""
    items = []
    for g in groups:
        tr, te = (T["gid"] != g) & (T["y"] >= 0), T["gid"] == g
        m = _fit_fall(T["X"][tr], T["y"][tr])
        P = Ps[int(T["pi"][te][0])]
        items.append((P, T["t"][te], m.predict_proba(T["X"][te])[:, 1], {g.split("/", 1)[1]}))
    return items


def pick_threshold(Ps, T):
    """只用訓練資料選 P(跌倒) 門檻：訓練資料裡的受試者互相做留一人，選事件 F1 最高的門檻
    （一樣高選比較低的門檻 → 召回率優先）。不碰測試資料。"""
    groups = sorted({g for g, y in zip(T["gid"], T["y"]) if not g.endswith("/") and y >= 0})
    if len(groups) < 2:
        return P_FALL
    items = _predict_groups(Ps, T, groups)
    best = max(THRESHOLDS, key=lambda thr: (round(fall_events(items, thr)["f1"], 6), -thr))
    return float(best)


THRESHOLDS = np.round(np.arange(0.05, 0.951, 0.05), 2)


def run_falls(train, test, loso):
    """(B) 兩段式跌倒警報。回傳 (測試 items、每折選到的門檻、特徵重要度、模型)
    items：[(Prepared, 候選時間, P(跌倒), 受試者集合 or None)]"""
    items, thrs, imps = [], [], []
    if loso:
        P = train[0]
        T = _cand_table([P])
        sess = P.s.meta["session"]
        for subj in P.s.meta["subjects"]:
            g = f"{sess}/{subj}"
            tr = {k: v[T["gid"] != g] for k, v in T.items()}
            thr = pick_threshold([P], tr)
            m = _fit_fall(tr["X"][tr["y"] >= 0], tr["y"][tr["y"] >= 0])
            imps.append(m.feature_importances_)
            te = T["gid"] == g
            p = m.predict_proba(T["X"][te])[:, 1]
            items.append((P, T["t"][te], p, {subj}))
            thrs.append(thr)
        model = None
    else:
        T = _cand_table(train)
        thr = pick_threshold(train, T)
        model = _fit_fall(T["X"][T["y"] >= 0], T["y"][T["y"] >= 0])
        imps.append(model.feature_importances_)
        for P in test:
            items.append((P, P.cd["t"], model.predict_proba(P.cd["X"])[:, 1], None))
            thrs.append(thr)
    return items, thrs, np.mean(imps, axis=0), model


def fall_events(items, thr, thrs=None):
    """thrs：每個 item 各自的門檻（留一人每折選的不一樣）；沒給就全部用 thr"""
    ts = thrs if thrs is not None else [thr] * len(items)
    return summarize([evaluate(t[p >= th], P.s, sj) for (P, t, p, sj), th in zip(items, ts)])


def main():
    ap = argparse.ArgumentParser(description="Random Forest：(A) 5 類活動辨識 (B) 兩段式跌倒警報")
    ap.add_argument("--train", nargs="+", required=True)
    ap.add_argument("--test", nargs="*", default=[])
    ap.add_argument("--loso", action="store_true", help="留一人（只用一個 --train session）")
    ap.add_argument("--context", action="store_true", help="(A) 多加「過去 10 秒」的動作指數特徵")
    args = ap.parse_args()
    if not args.loso and not args.test:
        ap.error("要給 --test 或 --loso（RF 會背答案，同一份資料訓練又測試沒有意義）")
    if args.loso and len(args.train) != 1:
        ap.error("--loso 只能搭配一個 --train session")

    print("讀資料、算特徵…")
    train = [Prepared(load_session(n, smooth=SMOOTH), args.context) for n in args.train]
    test = [Prepared(load_session(n, smooth=SMOOTH), args.context) for n in args.test]
    for P in train + test:
        cd = P.cd
        print(f"   {P.s.name}：校正 {P.cal.t1 - P.cal.t0:.0f} 秒（動作指數 {P.cal.mi:.2f}）｜"
              f"(A) 視窗 {len(P.X)} 個、有標籤 {int(np.sum(P.W['y'] >= 0))}、跌倒加密 +{len(P.XA)}｜"
              f"(B) 候選 {len(cd['t'])} 個（正 {int(np.sum(cd['y'] == 1))}、不確定 {int(np.sum(cd['y'] == -1))}）、"
              f"有候選的跌倒 {len(set(cd['fall_id'][cd['y'] == 1].tolist()))}/{len(P.s.falls)}")

    wm, ev_win, imp_a, model_a = run_windows(train, test, args.loso)
    items, thrs, imp_b, model_b = run_falls(train, test, args.loso)
    ev = fall_events(items, None, thrs)
    curve = []
    for thr in THRESHOLDS:
        e = fall_events(items, thr)
        curve.append({"p_fall": float(thr), "recall": e["recall"], "fa_per_hour": e["fa_per_hour"], "f1": e["f1"]})

    tag = "+".join(P.s.meta["session"] for P in train) + ("_ctx" if args.context else "")
    if args.loso:
        name, mode = f"{tag}_loso", "留一人"
    else:
        name, mode = f"{tag}_to_{'+'.join(P.s.meta['session'] for P in test)}", "跨 session"
        import joblib
        os.makedirs(os.path.join(ROOT, "models"), exist_ok=True)
        joblib.dump({"window_model": model_a, "window_features": names(args.context), "fall_model": model_b,
                     "fall_features": cands.NAMES, "k_cand": cands.K_CAND, "smooth": SMOOTH,
                     "context": args.context, "classes": CLASSES, "fall_threshold": thrs[0]},
                    os.path.join(ROOT, "models", f"rf_{name}.joblib"))

    # ---- 印結果 ----
    print(f"\n=== Random Forest｜{mode}：{name} ===")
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
    rule = load_rule(args)
    if rule:
        print(f"   對照 規則 B：{fmt(rule['result']['B']['test'])}")
    print("   門檻曲線：" + "｜".join(f"≥{c['p_fall']:.2f} {c['recall']:.0%}/{c['fa_per_hour']:.0f}"
                                  for c in curve if c["p_fall"] in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7)) + "（召回率/每小時誤報）")
    fa_names, fb_names = names(args.context), cands.NAMES
    ga = group_imp(fa_names, imp_a)
    print("(A) 特徵重要度（各組）：" + "、".join(f"{k} {v:.0%}" for k, v in ga.items()))
    top = np.argsort(imp_b)[::-1][:8]
    print("(B) 特徵重要度前 8：" + "、".join(f"{fb_names[i]} {imp_b[i]:.3f}" for i in top))

    os.makedirs(OUT, exist_ok=True)
    res = {"meta": {"mode": mode, "train": args.train, "test": args.test, "loso": args.loso,
                    "context": args.context, "smooth": SMOOTH, "trees": TREES, "p_fall": P_FALL,
                    "k_cand": cands.K_CAND, "fall_thresholds": thrs},
           "window": wm, "event_from_windows": ev_win, "event": ev, "curve": curve,
           "importance_windows": dict(zip(fa_names, map(float, imp_a))), "importance_windows_groups": ga,
           "importance_falls": dict(zip(fb_names, map(float, imp_b)))}
    with open(os.path.join(OUT, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    plot(res, rule, os.path.join(OUT, f"{name}.png"), f"{mode}：{name}")
    print(f"\n結果存到 {os.path.relpath(os.path.join(OUT, name), ROOT)}.json / .png")


def group_imp(fn, imp):
    g = {}
    for n_, v in zip(fn, imp):
        g[n_.split("_")[0]] = g.get(n_.split("_")[0], 0) + float(v)
    return dict(sorted(g.items(), key=lambda kv: -kv[1]))


def load_rule(args):
    """找同樣切法的規則版結果來對照"""
    t = "+".join(args.train)
    fn = f"{t}_loso.json" if args.loso else f"{t}_to_{'+'.join(args.test)}.json"
    p = os.path.join(ROOT, "results", "rule_baseline", fn)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def plot(res, rule, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 3, figsize=(18, 5.2))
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
    imp = res["importance_falls"]
    top = sorted(imp, key=imp.get, reverse=True)[:15][::-1]
    axes[1].barh(top, [imp[k] for k in top], color="#457b9d")
    axes[1].set_title("(B) 跌倒確認的特徵重要度（前 15）")
    axes[1].tick_params(axis="y", labelsize=8)
    ax = axes[2]
    cv = res["curve"]
    ax.plot([c["fa_per_hour"] for c in cv], [c["recall"] for c in cv], "o-", color="#2a9d8f", ms=3,
            label="(B) RF 兩段式（掃門檻，只是畫曲線）")
    e = res["event"]
    ax.plot(e["fa_per_hour"], e["recall"], "o", color="#2a9d8f", ms=10, mec="k", label="(B) 用訓練資料選的門檻")
    ew = res["event_from_windows"]
    ax.plot(ew["fa_per_hour"], ew["recall"], "s", color="#e9c46a", ms=9, mec="k", label="(A) 2 秒視窗 + 狀態機")
    if rule:
        rb = rule["result"]["B"]["test"]
        ax.plot(rb["fa_per_hour"], rb["recall"], "D", color="#6c757d", ms=9, mec="k", label="規則 B（同樣切法）")
    ax.set_xscale("symlog", linthresh=1)
    ax.set_xlabel("誤報（次/小時，平常時間）")
    ax.set_ylabel("跌倒召回率")
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="upper left")
    ax.set_title("跌倒警報，事件層級")
    fig.suptitle(f"Random Forest｜{title}")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


if __name__ == "__main__":
    main()
