"""
model_upgrade_dev.py — 決賽方案 1：只換模型、用現有資料比較【開發集結果，不是新成績】
⚠ S03／S03b 在初賽已經被看過，這裡的數字只能說「在看過的資料上，哪個做法看起來有希望」，
   不能宣稱比凍結的 RF 好（要有沒看過的新考卷才行，見 docs/finals/model_upgrade_plan.md 方案 2）。

比較（全部用同一組 33 個候選特徵、同一個候選門檻 3.5 倍）：
  rf   ＝ 凍結版的 Random Forest（300 棵）           hgb ＝ 梯度提升樹 HistGradientBoostingClassifier
  avg  ＝ rf 與 hgb 的機率平均（簡單集成）
  觀察窗：倒下後 2.5～7.5 秒（凍結版）vs 2.5～5.0 秒（警報早 2.5 秒）
評估：留一個 session 當測試（S01／S02／S03＋S03b 輪流），門檻只用訓練資料內部留一人選（和 train_rf 一樣），
      事件層級（events.evaluate：跌倒尖峰前 3～後 2 秒內有警報算抓到，15 秒合併）。
      另外用三個 session 全部訓練，重播 S04a 日常使用 44 分鐘看誤報。
用法：python ml/model_upgrade_dev.py → results/finals/model_upgrade_dev.json、.md 由人整理
"""
import json
import os

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier

import candidates as cands
import daily_use as du
from dataset import ROOT, calibration, load_session, mi_track
from events import evaluate, summarize
from prep import load_csv

GROUPS = {"S01": ["S01"], "S02": ["S02"], "S03": ["S03", "S03b"]}
POSTS = [7.5, 5.0]
THRESHOLDS = np.round(np.arange(0.05, 0.951, 0.05), 2)
DAILY = os.path.join(ROOT, "data", "raw", "nb", "S04a_20261215")
OUT = os.path.join(ROOT, "results", "finals")


def fit_rf(X, y):
    return RandomForestClassifier(n_estimators=300, min_samples_leaf=2, max_features="sqrt",
                                  class_weight="balanced_subsample", n_jobs=-1, random_state=0).fit(X, y)


def fit_hgb(X, y):
    return HistGradientBoostingClassifier(learning_rate=0.05, max_iter=300, min_samples_leaf=10,
                                          l2_regularization=1.0, class_weight="balanced",
                                          random_state=0).fit(X, y)


class Avg:
    def __init__(self, ms):
        self.ms = ms

    def predict_proba(self, X):
        return np.mean([m.predict_proba(X) for m in self.ms], axis=0)


def fit_avg(X, y):
    return Avg([fit_rf(X, y), fit_hgb(X, y)])


MODELS = {"rf": fit_rf, "hgb": fit_hgb, "avg": fit_avg}


def table(names, post_end):
    """候選表：一列一個候選；gid = session/受試者"""
    rows = []
    for n in names:
        s = load_session(n, smooth=10)
        cal = calibration(s)
        tm, mi = mi_track(s)
        cd = cands.session_candidates(s, tm, mi, cal, post=(cands.POST[0], post_end))
        rows.append((s, cd))
    return rows


def stack(rows):
    X = np.vstack([cd["X"] for _, cd in rows])
    y = np.concatenate([cd["y"] for _, cd in rows])
    gid = np.concatenate([[f"{s.meta['session']}/{o}" for o in cd["owner"]] for s, cd in rows])
    return X, y, gid


def events_at(items, thr):
    return summarize([evaluate(t[p >= thr], s) if subj is None else evaluate(t[p >= thr], s, subj)
                      for s, t, p, subj in items])


def pick_threshold(rows, fit):
    """訓練資料內部留一人（session/受試者）選事件 F1 最高的門檻；一樣高選低的（召回率優先）"""
    X, y, gid = stack(rows)
    groups = sorted({g for g, yy in zip(gid, y) if not g.endswith("/") and yy >= 0})
    items, off = [], 0
    owners = []
    for s, cd in rows:
        owners += [(s, k) for k in range(len(cd["t"]))]
    for g in groups:
        tr, te = (gid != g) & (y >= 0), gid == g
        m = fit(X[tr], y[tr])
        p = m.predict_proba(X[te])[:, 1]
        idx = np.flatnonzero(te)
        s = owners[idx[0]][0]
        t = np.array([rows_t(rows, i) for i in idx])
        items.append((s, t, p, {g.split("/", 1)[1]}))
    return float(max(THRESHOLDS, key=lambda thr: (round(events_at(items, thr)["f1"], 6), -thr)))


def rows_t(rows, i):
    for s, cd in rows:
        if i < len(cd["t"]):
            return cd["t"][i]
        i -= len(cd["t"])
    raise IndexError


def daily_alarms(model, thr, post_end):
    mdl = {"fall_model": model, "fall_threshold": thr, "k_cand": cands.K_CAND, "smooth": 10,
           "post": (cands.POST[0], post_end)}
    rows = du.read_labels(DAILY)
    r0 = next(r for r in rows if r["label"] == "empty" and r["block"] == "empty_start" and not r["bad"])
    g = du.replay(load_csv(os.path.join(DAILY, "csi.csv")), mdl, None, r0["t_start"])
    ps = sorted((c["p"] for c in g["cands"]), reverse=True)
    return len(du.merge([c["t"] for c in g["cands"] if c["alarm"]])), ps[:3]


def short(e):
    return {"detected": e["detected"], "falls": e["falls"], "clear": f"{e['clear_detected']}/{e['clear_falls']}",
            "fa_per_hour": round(e["fa_per_hour"], 1), "f1": round(e["f1"], 3)}


def main():
    res = {"note": "決賽方案 1：開發集比較（S03 已看過），不是新成績；凍結的 RF 與初賽數字不變", "runs": []}
    for pe in POSTS:
        tabs = {k: table(v, pe) for k, v in GROUPS.items()}
        for name, fit in MODELS.items():
            folds, items = {}, []
            for test in GROUPS:
                train_rows = [r for k, v in tabs.items() if k != test for r in v]
                thr = pick_threshold(train_rows, fit)
                X, y, _ = stack(train_rows)
                m = fit(X[y >= 0], y[y >= 0])
                its = [(s, cd["t"], m.predict_proba(cd["X"])[:, 1], None) for s, cd in tabs[test]]
                items += [(s, t, p >= thr) for s, t, p, _ in its]
                folds[test] = {"thr": thr, **short(events_at(its, thr))}
            allev = summarize([evaluate(t[a], s) for s, t, a in items])
            # 三個 session 全部訓練 → S04a 日常
            all_rows = [r for v in tabs.values() for r in v]
            thr_all = pick_threshold(all_rows, fit)
            X, y, _ = stack(all_rows)
            n_daily, top = daily_alarms(fit(X[y >= 0], y[y >= 0]), thr_all, pe)
            run = {"model": name, "post_end": pe, "folds": folds, "all_folds": short(allev),
                   "daily_S04a": {"thr": thr_all, "alarms": n_daily, "top_p": [round(p, 3) for p in top]}}
            res["runs"].append(run)
            print(f"{name:4s} 2.5～{pe} 秒｜" + "｜".join(f"{k} {v['detected']}/{v['falls']} {v['fa_per_hour']}/h F1 {v['f1']}"
                                                   for k, v in folds.items())
                  + f"｜合計 F1 {run['all_folds']['f1']}｜S04a 誤報 {n_daily}（門檻 {thr_all}）", flush=True)
    json.dump(res, open(os.path.join(OUT, "model_upgrade_dev.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("→ results/finals/model_upgrade_dev.json")


if __name__ == "__main__":
    main()
