"""
train_demo.py — 決賽展示用的「桌子擺位」模型【展示用，不是期末成績；凍結的浴室模型與 7/12、F1 0.67 不變】

為什麼要另外訓練：展場是開放空間，板子擺在桌子兩端，和浴室的反射環境完全不同；浴室模型搬不過去，
展場規則（config/booth.yaml）在浴室日常每小時誤報 49 次。所以比賽前一晚在桌子擺位錄 T01
（tools/record_session.py --layout table），用和浴室「完全相同」的兩段式方法（候選 → 隨機森林）重新訓練。

用法：
  python tools/check_session.py data/raw/table/T01_<日期>     # 先對齊標籤
  python ml/prep.py data/raw/table/T01_<日期>                  # 前處理 → data/processed/table/T01.npz
  python ml/train_demo.py --train table/T01                    # 評估＋存 models/demo_table.joblib
評估：每位受試者輪流當「沒看過的人」（留一人），報告抓到幾次、每小時誤報幾次，並和展場規則比較。
      資料只有一晚、兩個人，數字只代表「這個擺位能不能 demo」，不能和期末測試比。
最終模型：用全部資料重新訓練；門檻用留一人選（和浴室模型同一套 pick_threshold）。
"""
import argparse
import json
import os

import joblib
import numpy as np

import candidates as cands
from dataset import C, CLASSES, ROOT, load_session
from features import names
from events import fmt
from realtime import BoothRule
from train_rf import (SMOOTH, THRESHOLDS, Prepared, _cand_table, _fit_fall, _predict_groups, fall_events,
                      new_model, pick_threshold)

OUT_MODEL = os.path.join(ROOT, "models", "demo_table.joblib")
OUT_JSON = os.path.join(ROOT, "results", "finals", "demo_table.json")


def main():
    ap = argparse.ArgumentParser(description="決賽展示：桌子擺位模型（展示用，非期末成績）")
    ap.add_argument("--train", nargs="+", required=True, help="例如 table/T01（可以多段）")
    ap.add_argument("--out", default=OUT_MODEL)
    ap.add_argument("--threshold", type=float, default=None, help="手動指定 P(跌倒) 門檻（預設用留一人選）")
    args = ap.parse_args()

    print("讀資料、算特徵…")
    Ps = [Prepared(load_session(n, smooth=SMOOTH), False) for n in args.train]
    for P in Ps:
        cd = P.cd
        print(f"   {P.s.name}：受試者 {','.join(P.s.meta['subjects'])}｜校正動作指數 {P.cal.mi:.3f}｜"
              f"候選 {len(cd['t'])}（跌倒 {int(np.sum(cd['y'] == 1))}）｜有候選的跌倒 "
              f"{len(set(cd['fall_id'][cd['y'] == 1].tolist()))}/{len(P.s.falls)}")

    # ---- 評估：留一人（每個 session/受試者 輪流當測試） ----
    T = _cand_table(Ps)
    groups = sorted({g for g, y in zip(T["gid"], T["y"]) if not g.endswith("/") and y >= 0})
    if len(groups) < 2:
        raise SystemExit("至少要 2 位受試者才能做留一人評估")
    items = _predict_groups(Ps, T, groups)
    thr = args.threshold if args.threshold is not None else pick_threshold(Ps, T)
    ev = fall_events(items, thr)
    curve = [{"p": float(t), **{k: fall_events(items, t)[k] for k in ("recall", "fa_per_hour", "f1")}} for t in THRESHOLDS]
    # 對照：展場規則（同一批候選、同一把尺）
    rule = BoothRule()
    rule_items = [(P, t, rule.predict_proba(T["X"][T["gid"] == g])[:, 1], sj)
                  for (P, t, _, sj), g in zip(items, groups)]
    ev_rule = fall_events(rule_items, 0.99)

    line = fmt

    print(f"\n=== 桌子擺位：留一人評估（{'、'.join(groups)}）【展示用，非期末成績】===")
    print(f"隨機森林（門檻 {thr:.2f}）：{line(ev)}")
    print(f"展場規則（config/booth.yaml）：{line(ev_rule)}")
    if ev["missed"]:
        print(f"   漏掉：{'、'.join(ev['missed'])}")
    if ev["fa_where"]:
        print(f"   誤報發生在：{'、'.join(f'{k} {v} 次' for k, v in ev['fa_where'].items())}")
    print("   門檻曲線：" + "｜".join(f"≥{c['p']:.2f} {c['recall']:.0%}/{c['fa_per_hour']:.0f}"
                                  for c in curve if c["p"] in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7)) + "（召回率/每小時誤報）")

    # ---- 最終模型：全部資料 ----
    Xw = np.vstack([np.vstack([P.X[P.W["y"] >= 0], P.XA]) for P in Ps])
    yw = np.concatenate([np.r_[P.W["y"][P.W["y"] >= 0], P.A["y"]] for P in Ps])
    wm = new_model().fit(Xw, yw)
    fm = _fit_fall(T["X"][T["y"] >= 0], T["y"][T["y"] >= 0])
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    joblib.dump({"window_model": wm, "window_features": names(False), "fall_model": fm,
                 "fall_features": cands.NAMES, "k_cand": cands.K_CAND, "smooth": SMOOTH, "context": False,
                 "classes": CLASSES, "fall_threshold": float(thr), "demo": "table",
                 "trained_on": args.train}, args.out)
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"note": "決賽展示用的桌子擺位模型（比賽前一晚錄製，兩位受試者）：展示用，不是期末成績",
                   "train": args.train, "threshold": thr, "loso": ev, "booth_rule": ev_rule, "curve": curve,
                   "classes_seen": {c: int(np.sum(yw == C[c])) for c in CLASSES}}, f, ensure_ascii=False, indent=1,
                  default=str)
    print(f"\n模型存到 {os.path.relpath(args.out, ROOT)}（門檻 {thr:.2f}）；結果 {os.path.relpath(OUT_JSON, ROOT)}")


if __name__ == "__main__":
    main()
