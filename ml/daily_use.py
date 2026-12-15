"""
daily_use.py — 決賽 W3：日常使用誤報測試【決賽補充實驗，非期末測試】
用凍結的最終版 RF（models/rf_S01+S02_to_S03+S03b.joblib、門檻 0.40）重播日常使用的錄製檔，
不重新訓練、不調門檻。和真的部署一樣：從「開頭沒人」那一刻按下啟動、前 60 秒校正，接著一路監測到結尾。
  python ml/daily_use.py data/raw/nb/S04a_<日期> [data/raw/nb/S04b_<日期> ...]
算三件事，存到 results/finals/daily_use/（不覆蓋 results/ 其他檔案）：
  1. 誤報次數、每小時誤報（15 秒內的多次警報算一次，和 events.MERGE 一樣），開閘門（實際部署）／不開閘門兩種
  2. 觀察品質閘門：正常／品質下降／無法判定 各佔多少時間（不含校正），無法判定的原因
  3. 逐筆分析：每一次警報的時間、受試者、當時語音提示在做什麼、P(跌倒)、尖峰倍數，一筆一張動作指數圖
     「原因歸類」要人看圖填（寫進 results/finals/daily_use.md）
也可以拿有標籤的舊 session 試跑（例如 S03：那裡的「警報」大多是真跌倒，只用來確認程式能跑）。
"""
import csv
import json
import os
import sys
from collections import Counter

import joblib
import numpy as np

import realtime as rt
from dataset import ROOT
from events import MERGE
from prep import load_csv
from quality_gate import DEGRADED, OK, UNAVAILABLE, QualityGate, load_config

OUT = os.path.join(ROOT, "results", "finals", "daily_use")
CN_STATE = {OK: "正常", DEGRADED: "品質下降", UNAVAILABLE: "無法判定"}
CN_DETAIL = {"wash_hands": "洗手", "brush_teeth": "刷牙", "toilet": "上廁所（坐馬桶）", "face": "洗臉、整理頭髮",
             "shower": "淋浴區（假裝洗澡）", "tidy": "整理東西", "enter": "進浴室、關門", "leave": "離開浴室、關門",
             "empty_between": "浴室沒人（兩輪之間）", "empty": "浴室沒人", "settle": "開始錄沒人"}


def read_labels(folder):
    p = os.path.join(folder, "labels.csv")
    if not os.path.exists(p):
        return []
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    for r in rows:
        r["t_start"], r["t_end"], r["bad"] = float(r["t_start"]), float(r["t_end"]), int(r["bad"] or 0)
    return rows


def row_at(rows, t):
    return next((r for r in rows if r["t_start"] <= t < r["t_end"]), None)


def replay(d, model, gate, t_from, chunk=9):
    """和 realtime.replay 一樣的餵法，另外記下：B 時鐘 ↔ Mac 時間的對照、完整的動作指數軌跡、閘門每秒的狀態與原因"""
    if t_from is not None:
        k = d["th"] >= t_from
        d = {key: (v[k] if isinstance(v, np.ndarray) and len(v) == len(k) else v) for key, v in d.items()}
    eng = rt.Engine(model, log=lambda s: None, gate=gate)
    pairs, mi_t, mi_x, mi_seg, hist = [], [], [], [], []
    next_eval = d["th"][0] + 1.0
    for a, b in rt.chunks(d["th"], chunk, split_gaps=gate is not None):
        th = d["th"][a:b]
        if gate is not None:
            while next_eval <= th[0]:
                q = gate.evaluate(next_eval, calibrated=eng.cal is not None)
                hist.append((next_eval, q.state, "、".join(r for r in q.reasons if r != "恢復中")))
                next_eval += 1.0
            gate.add_packets(th, d["ids"][a:b])
            eng.gate_now = th[-1]
        n0 = eng.mi.g0 + eng.mi.n
        eng.feed(d["lts"][a:b], d["agc"][a:b], d["fft"][a:b], d["raw"][a:b])
        new = eng.mi.g0 + eng.mi.n - n0
        if 0 < new <= eng.mi.n:
            if gate is not None:
                gate.add_mi(eng.mi.X[-new:])
            mi_t += list(eng.mi.T[-new:])
            mi_x += list(eng.mi.X[-new:])
            mi_seg += [eng.seg] * new
        if eng.last_lts is not None:
            pairs.append((eng.seg, (eng.last_lts + eng.wrap) / 1e6, float(th[-1])))
    # 每一段（B 重開就換一段）各自擬合 B 時鐘 → Mac 時間
    fit = {}
    P = np.array(pairs)
    for sg in np.unique(P[:, 0]).astype(int):
        m = P[:, 0] == sg
        fit[sg] = np.polyfit(P[m, 1], P[m, 2], 1) if m.sum() >= 2 else (1.0, P[m, 2][0] - P[m, 1][0])
    to_host = lambda sg, t: fit[sg][0] * t + fit[sg][1]           # noqa: E731
    mi_t = np.array([to_host(sg, t) for sg, t in zip(mi_seg, mi_t)])
    cal_mi = eng.cal.mi if eng.cal is not None else np.nan
    cands = [{"t": float(to_host(sg, c)), "p": round(float(p), 3), "alarm": bool(al)}
             for sg, c, p, al in eng.all_cands]
    for c in cands:
        j = np.argmin(np.abs(mi_t - c["t"]))
        c["peak_x"] = round(float(mi_x[j] / cal_mi), 2)
    supp = [{"t": float(to_host(eng.seg, c)), "p": round(float(p), 3), "why": w} for c, p, w in eng.suppressed]
    return {"d": d, "eng": eng, "cands": cands, "suppressed": supp, "hist": hist,
            "mi_t": mi_t, "mi_x": np.array(mi_x) / cal_mi, "cal_mi": cal_mi, "n_seg": eng.seg + 1}


def activity_of(r):
    """標籤列 → 活動名稱（區塊之間、準備時間算「進出／準備」）"""
    if r is None:
        return "進出／準備（區塊之間）"
    if r["label"] == "empty":
        return "沒人"
    return CN_DETAIL.get(r["detail"], r["detail"])


def by_activity(rows, hist, cands, t_mon0):
    """每種活動：秒數、閘門三種狀態的比例、候選數、最高 P"""
    out = {}
    for t, state, _ in hist:
        a = activity_of(row_at(rows, t))
        o = out.setdefault(a, {"s": 0, OK: 0, DEGRADED: 0, UNAVAILABLE: 0, "cands": 0, "p_max": 0.0})
        o["s"] += 1
        o[state] += 1
    for c in cands:
        if c["t"] < t_mon0:
            continue
        a = activity_of(row_at(rows, c["t"]))
        o = out.setdefault(a, {"s": 0, OK: 0, DEGRADED: 0, UNAVAILABLE: 0, "cands": 0, "p_max": 0.0})
        o["cands"] += 1
        o["p_max"] = max(o["p_max"], c["p"])
    return {a: {"s": o["s"], "unavailable": round(o[UNAVAILABLE] / max(o["s"], 1), 3),
                "degraded": round(o[DEGRADED] / max(o["s"], 1), 3), "cands": o["cands"], "p_max": o["p_max"]}
            for a, o in sorted(out.items(), key=lambda kv: -kv[1]["s"])}


def reason_groups(why):
    """「無法判定」的原因歸成幾類（一秒可以同時有好幾個原因）"""
    g = Counter()
    for text, n in why.items():
        keys = [k for k, w in (("遺失", "遺失"), ("封包太少", "封包太少"), ("底噪", "環境太吵"), ("校正中", "校正中"),
                               ("中斷", "資料中斷"), ("恢復中", "恢復中")) if k in text] or [text or "（其他）"]
        for k in keys:
            g[k] += n
    return dict(g.most_common())


def merge(times):
    out, last = [], -np.inf
    for t in sorted(times):
        if t - last >= MERGE:
            out.append(t)
            last = t
    return out


def analyze(folder, model):
    name = os.path.basename(os.path.normpath(folder))
    rows = read_labels(folder)
    meta = json.load(open(os.path.join(folder, "meta.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(folder, "meta.json")) else {}
    d = load_csv(os.path.join(folder, "csi.csv"))
    r0 = next((r for r in rows if r["label"] == "empty" and r["block"] == "empty_start" and not r["bad"]), None)
    t_from = r0["t_start"] if r0 else None
    print(f"\n=== {name}：重播（從 {'開頭沒人' if r0 else '檔案開頭'} 開始，前 {rt.CAL_SEC:.0f} 秒校正）===")
    g = replay(d, model, QualityGate(load_config()), t_from)
    ng = replay(d, model, None, t_from)
    t0 = g["d"]["th"][0]
    t_mon0, t_end = t0 + rt.CAL_SEC, g["d"]["th"][-1]
    hours = (t_end - t_mon0) / 3600

    def span(pred):
        return sum(max(0.0, min(r["t_end"], t_end) - max(r["t_start"], t_mon0)) for r in rows if pred(r))
    use_s = span(lambda r: r["block"] == "daily_use" and r["label"] != "empty" and not r["bad"])
    bad_s = span(lambda r: r["bad"])
    alarms = merge([c["t"] for c in g["cands"] if c["alarm"]])
    alarms_ng = merge([c["t"] for c in ng["cands"] if c["alarm"]])

    hist = [h for h in g["hist"] if h[0] >= t_mon0 + 1.0]
    st = Counter(h[1] for h in hist)
    n_h = max(len(hist), 1)
    why = Counter(h[2] for h in hist if h[1] == UNAVAILABLE)
    unav_use = [h for h in hist if h[1] == UNAVAILABLE and (r := row_at(rows, h[0])) and r["block"] == "daily_use"
                and r["label"] != "empty"]

    events = []
    for k, t in enumerate(alarms, 1):
        c = next(c for c in g["cands"] if c["alarm"] and c["t"] >= t - 1e-6)
        r = row_at(rows, t)
        events.append({"no": k, "t": round(t, 2), "min": round((t - t0) / 60, 2), "p": c["p"], "peak_x": c["peak_x"],
                       "subject": r["subject"] if r else "", "block": r["block"] if r else "",
                       "detail": r["detail"] if r else "", "doing": CN_DETAIL.get(r["detail"], r["detail"]) if r else "",
                       "bad_block": bool(r["bad"]) if r else False})
    non_alarm = sorted((c for c in g["cands"] if not c["alarm"]), key=lambda c: -c["p"])[:5]
    for c in non_alarm:
        r = row_at(rows, c["t"])
        c.update({"min": round((c["t"] - t0) / 60, 2), "subject": r["subject"] if r else "",
                  "doing": CN_DETAIL.get(r["detail"], r["detail"]) if r else "（區塊之間）"})
    act = by_activity(rows, hist, g["cands"], t_mon0)
    res = {"session": name, "folder": os.path.relpath(folder, ROOT), "subjects": meta.get("subjects"),
           "daily_use_rounds": meta.get("daily_use"), "segments": g["n_seg"],
           "monitored_min": round((t_end - t_mon0) / 60, 1), "in_use_min": round(use_s / 60, 1),
           "bad_min": round(bad_s / 60, 1), "cal_mi": round(float(g["cal_mi"]), 4),
           "candidates": len(g["cands"]), "alarms": len(alarms), "alarms_per_hour": round(len(alarms) / hours, 2),
           "alarms_no_gate": len(alarms_ng), "alarms_per_hour_no_gate": round(len(alarms_ng) / hours, 2),
           "suppressed_by_gate": g["suppressed"],
           "gate_share": {CN_STATE[k]: round(st[k] / n_h, 4) for k in (OK, DEGRADED, UNAVAILABLE)},
           "gate_unavailable_in_use_s": len(unav_use), "gate_unavailable_reasons": reason_groups(why),
           "by_activity": act, "p_hist": {f">={x}": sum(c["p"] >= x for c in g["cands"]) for x in (0.2, 0.3, 0.35, 0.4)},
           "events": events, "top_non_alarm_candidates": non_alarm,
           "note": "決賽補充實驗，非期末測試；凍結模型、門檻 0.40，未重新訓練"}
    plot(name, g, rows, alarms, t0, t_mon0, t_end, float(model["k_cand"]))
    return res


def plot(name, g, rows, alarms, t0, t_mon0, t_end, k):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Heiti TC", "PingFang TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    os.makedirs(OUT, exist_ok=True)
    tm, x = (g["mi_t"] - t0) / 60, g["mi_x"]
    fig, ax = plt.subplots(figsize=(14, 3.6))
    for r in rows:
        if r["block"] == "daily_use" and r["label"] != "empty":
            ax.axvspan((r["t_start"] - t0) / 60, (r["t_end"] - t0) / 60, color="#e3f1ef", lw=0)
    for h in g["hist"]:
        if h[1] == UNAVAILABLE and h[0] >= t_mon0:
            ax.axvspan((h[0] - 1 - t0) / 60, (h[0] - t0) / 60, color="#bbbbbb", lw=0)
    ax.plot(tm, x, lw=0.6, color="#14213d")
    ax.axhline(k, color="#e9a23b", lw=0.8, ls="--", label=f"候選門檻 {k} 倍")
    ax.axvline((t_mon0 - t0) / 60, color="#888", lw=0.8, ls=":")
    for t in alarms:
        ax.axvline((t - t0) / 60, color="#c8553d", lw=1.2)
    ax.set_yscale("log")
    ax.set_xlabel("分鐘（從按下啟動算起；虛線前是校正）")
    ax.set_ylabel("動作指數 ÷ 校正值")
    ax.set_title(f"{name}：日常使用（淺綠＝有人在用、灰＝無法判定、紅線＝警報 {len(alarms)} 次）【決賽補充實驗】")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, f"{name}_overview.png"), dpi=130)
    plt.close(fig)
    if not alarms:
        return
    n = len(alarms)
    cols = min(n, 3)
    fig, axs = plt.subplots((n + cols - 1) // cols, cols, figsize=(5 * cols, 2.8 * ((n + cols - 1) // cols)),
                            squeeze=False)
    for i, t in enumerate(alarms):
        a = axs[i // cols][i % cols]
        m = (g["mi_t"] >= t - 20) & (g["mi_t"] <= t + 15)
        a.plot(g["mi_t"][m] - t, x[m], lw=0.8, color="#14213d")
        a.axhline(k, color="#e9a23b", lw=0.8, ls="--")
        a.axvspan(2.5, 7.5, color="#e3f1ef", lw=0)
        for r in rows:
            if r["t_end"] > t - 20 and r["t_start"] < t + 15 and r["t_start"] > t - 20:
                a.axvline(r["t_start"] - t, color="#aaa", lw=0.6)
                a.text(r["t_start"] - t + 0.3, 0.03, CN_DETAIL.get(r["detail"], r["detail"]), fontsize=7,
                       rotation=90, va="bottom", color="#5c6672", transform=a.get_xaxis_transform())
        r = row_at(rows, t)
        c = next(c for c in g["cands"] if c["alarm"] and c["t"] >= t - 1e-6)
        a.set_title(f"#{i + 1} {(t - t0) / 60:.1f} 分｜{r['subject'] if r else ''} "
                    f"{CN_DETAIL.get(r['detail'], r['detail']) if r else '?'}｜P {c['p']:.2f}", fontsize=9)
        a.set_yscale("log")
        a.set_xlabel("秒（0＝尖峰；淺綠＝看「之後」的 2.5～7.5 秒）", fontsize=8)
    for j in range(n, axs.size):
        axs[j // cols][j % cols].axis("off")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, f"{name}_alarms.png"), dpi=130)
    plt.close(fig)


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    model = joblib.load(rt.MODEL)
    print(f"凍結模型 {os.path.relpath(rt.MODEL, ROOT)}｜跌倒門檻 {model['fall_threshold']}｜候選 {model['k_cand']} 倍")
    os.makedirs(OUT, exist_ok=True)
    allr = []
    for f in sys.argv[1:]:
        r = analyze(f, model)
        allr.append(r)
        json.dump(r, open(os.path.join(OUT, f"{r['session']}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    print("\n| 錄製代號 | 監測時長 | 其中有人在用 | 誤報次數 | 每小時誤報 | （不開閘門） | 無法判定比例 |")
    print("|---|---|---|---|---|---|---|")
    for r in allr:
        print(f"| {r['session']} | {r['monitored_min']} 分 | {r['in_use_min']} 分 | {r['alarms']} | "
              f"{r['alarms_per_hour']} | {r['alarms_no_gate']}（{r['alarms_per_hour_no_gate']}/時） | "
              f"{r['gate_share']['無法判定']:.1%} |")
    if len(allr) > 1:
        mins = sum(r["monitored_min"] for r in allr)
        n = sum(r["alarms"] for r in allr)
        print(f"| 合計 | {mins:.1f} 分 | {sum(r['in_use_min'] for r in allr):.1f} 分 | {n} | {n / mins * 60:.2f} | "
              f"{sum(r['alarms_no_gate'] for r in allr)} | — |")
    print("\n逐筆（原因歸類請看 *_alarms.png 後填進 results/finals/daily_use.md）：")
    print("| # | 錄製 | 時間（分） | 受試者 | 當時在做什麼 | P(跌倒) | 尖峰倍數 | 原因歸類 |")
    print("|---|---|---|---|---|---|---|---|")
    for r in allr:
        for e in r["events"]:
            print(f"| {e['no']} | {r['session']} | {e['min']} | {e['subject']} | {e['doing']} | {e['p']} | "
                  f"{e['peak_x']} | （待填） |")
        for s in r["suppressed_by_gate"]:
            print(f"|  | {r['session']} | 閘門擋下 | | | {s['p']} | | {s['why']} |")
    for r in allr:
        print(f"\n{r['session']}：各活動的閘門狀態、候選與最高 P（候選 P 分布 {r['p_hist']}）")
        print("| 活動 | 秒數 | 無法判定 | 品質下降 | 候選數 | 最高 P |")
        print("|---|---|---|---|---|---|")
        for a, o in r["by_activity"].items():
            print(f"| {a} | {o['s']} | {o['unavailable']:.0%} | {o['degraded']:.0%} | {o['cands']} | {o['p_max']:.3f} |")
        print("無法判定的原因（秒，可重複）：", r["gate_unavailable_reasons"])
        print("沒觸發的最高候選：", [(c["min"], c["subject"], c["doing"], c["p"], c["peak_x"])
                                for c in r["top_non_alarm_candidates"]])
    print(f"\n圖與 JSON：{os.path.relpath(OUT, ROOT)}/")


if __name__ == "__main__":
    main()
