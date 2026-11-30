"""
events.py — 事件層級的跌倒評估（規則版、RF、1D-CNN 共用同一把尺）
系統真正要回答的問題是：
  ① 每一次跌倒，有沒有發出警報？        → 召回率（recall）
  ② 平常沒跌倒的時候，一小時誤報幾次？    → 誤報率（次/小時）
而不是「每個 2 秒視窗分對幾個」。模型只要交出一串「警報的事件時間」，就能用這裡打分數。
"""
import numpy as np

from dataset import eval_spans

MATCH = (-3.0, 2.0)   # 警報的事件時間落在跌倒尖峰前 3 秒～後 2 秒 → 算抓到這次跌倒（慢慢倒的人會提早衝過門檻）
AFTER_FALL = 3.0      # 跌倒尖峰前 3 秒到「躺著」結束，不算進「平常時間」（誤報率的分母）
MERGE = 15.0          # 15 秒內的多次警報算同一次（家人只會收到一則通知）


def evaluate(event_times, s, subjects=None):
    """event_times：模型每次警報對應的事件時間（Mac 時間，秒）。
    subjects：只評估這些受試者的時段（None = 全部，含開頭結尾沒人）。
    合併只用在「算次數」：任何一次警報對上跌倒就算抓到，不會因為前面剛誤報過、還在冷卻中就漏掉
    （S01 試過在偵測端冷卻 15 秒：走到軟墊旁就先誤報，接著的真跌倒被冷卻吃掉，規則 A 召回率最多只到 61%）。"""
    falls = [f for f in s.falls if subjects is None or f["subject"] in subjects]
    spans = eval_spans(s, subjects)
    detected = np.zeros(len(falls), bool)
    n_true, fa, n_outside = 0, [], 0
    last = -np.inf                  # 上一次「算進次數」的警報時間
    for t in np.sort(np.asarray(event_times, float)):
        hit = [k for k, f in enumerate(falls) if f["peak"] + MATCH[0] <= t <= f["peak"] + MATCH[1]]
        merged = t - last < MERGE
        if hit:
            detected[hit] = True
            if not merged:
                n_true += 1
                last = t
        elif merged:
            continue
        elif any(a <= t < b for a, b in spans):
            last = t
            row = next((r for r in s.rows if r["t_start"] <= t < r["t_end"] and not r["bad"]), None)
            fa.append({"t": float(t), "subject": row["subject"] if row else "",
                       "where": f"{row['block']}/{row['detail']}" if row else "?"})
        else:
            n_outside += 1          # 區塊之間（準備倒數、等 Enter）：沒有標籤，不算對也不算錯
    sec = sum(b - a for a, b in spans)
    sec -= sum(min(f["lying_end"], f["peak"] + 30) - (f["peak"] - AFTER_FALL) for f in falls)
    clear = np.array([not f["weak"] for f in falls], bool)
    return {"n_falls": len(falls), "tp": int(detected.sum()), "n_true_alarms": n_true, "fa": len(fa),
            "normal_hours": sec / 3600, "n_outside": n_outside, "detected": detected.tolist(),
            "n_clear": int(clear.sum()), "tp_clear": int(detected[clear].sum()),
            "missed": [f"{f['subject']} {f['detail']}{'（弱）' if f['weak'] else ''}"
                       for f, d in zip(falls, detected) if not d],
            "fa_list": fa}


QUIET = ("empty", "still", "lying")   # 「不在動」：跌倒後不可能真的變成沒人，所以判成沒人也算不動


def alarms_from_probs(tc, proba, p_fall=0.5, confirm=True, delay=2.5, dur=5.0, quiet_frac=0.8, hop=0.5):
    """ML 模型（RF、CNN）的狀態機，和規則 B 同一個邏輯：
      候選：某個視窗 P(跌倒) ≥ p_fall（連續好幾個只取第一個）
      確認：候選之後第 delay～delay+dur 秒的視窗，八成以上判成「不在動」（QUIET）→ 警報
    tc：每個視窗的中心時間（依時間排序）；proba：(n, 5) 各類別機率。回傳警報的事件時間。
    confirm=False → 只看跌倒視窗（對應規則 A）"""
    from dataset import C
    fall = proba[:, C["fall"]] >= p_fall
    prev = np.r_[False, fall[:-1]] & (np.r_[np.inf, np.diff(tc)] <= hop * 1.5)
    cand = np.where(fall & ~prev)[0]
    if not confirm:
        return tc[cand]
    quiet = np.isin(proba.argmax(axis=1), [C[c] for c in QUIET])
    out = []
    for i in cand:
        a, b = np.searchsorted(tc, [tc[i] + delay, tc[i] + delay + dur])
        if b - a >= 0.9 * dur / hop and quiet[a:b].mean() >= quiet_frac:
            out.append(tc[i])
    return np.array(out)


def summarize(results):
    """把好幾份 evaluate() 的結果加總（例如留一人的 3 折），算召回率、誤報率、F1。"""
    n = sum(r["n_falls"] for r in results)
    tp = sum(r["tp"] for r in results)
    nt = sum(r["n_true_alarms"] for r in results)
    fa = sum(r["fa"] for r in results)
    hrs = sum(r["normal_hours"] for r in results)
    nc = sum(r["n_clear"] for r in results)
    tpc = sum(r["tp_clear"] for r in results)
    recall = tp / n if n else float("nan")
    prec = nt / (nt + fa) if nt + fa else 0.0
    f1 = 2 * prec * recall / (prec + recall) if prec + recall else 0.0
    where = {}
    for r in results:
        for x in r["fa_list"]:
            where[x["where"]] = where.get(x["where"], 0) + 1
    return {"falls": n, "detected": tp, "recall": recall, "clear_falls": nc, "clear_detected": tpc,
            "recall_clear": tpc / nc if nc else float("nan"), "false_alarms": fa, "normal_hours": hrs,
            "fa_per_hour": fa / hrs if hrs else float("nan"), "precision": prec, "f1": f1,
            "missed": [m for r in results for m in r["missed"]],
            "fa_where": dict(sorted(where.items(), key=lambda kv: -kv[1]))}


def fmt(m):
    return (f"抓到 {m['detected']}/{m['falls']} 次跌倒（召回率 {m['recall']:.0%}；"
            f"清楚的 {m['clear_detected']}/{m['clear_falls']}）｜誤報 {m['false_alarms']} 次 / "
            f"{m['normal_hours'] * 60:.0f} 分鐘 = {m['fa_per_hour']:.1f} 次/小時｜F1 {m['f1']:.2f}")
