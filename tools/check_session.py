"""
check_session.py — 錄完一個 session 馬上檢查：封包品質、各類別的量、標籤和訊號對不對得上
用法：
  python tools/check_session.py data/raw/school/S01_20261130
會印出：
  1. 封包品質：筆數/秒、掉包、跳檔封包、增益有沒有變
  2. 各類別：秒數、段數、正規化動作指數（和「沒人」比幾倍）
  3. 跌倒對齊：每次跌倒在語音後幾秒出現尖峰；看不出尖峰的會標 ⚠（要重錄或檢查）
  4. 跌倒 vs 困難負樣本：尖峰高度比較（規則版能不能分得開）
  5. 形狀相關：開頭沒人 vs 結尾沒人（環境有沒有變）、靜止的人／躺著 vs 沒人
輸出（存在同一個資料夾）：
  check.png            整場時間軸：動作指數＋標籤色帶（每列 5 分鐘）
  check_falls.png      每次跌倒，語音前 3 秒到後 12 秒的動作指數疊在一起
  labels_aligned.csv   跌倒標籤對齊到真正倒下的時間（訓練用這個檔）
"""
import argparse
import csv
from collections import Counter
import json
import os

import numpy as np
from csi_common import amplitude, normalize_packets, valid_subcarrier_mask

WIN, STEP = 50, 5            # 動作指數：50 筆（約 0.55 秒）一個視窗，每 5 筆算一次
FALL_SEARCH = (-0.5, 4.0)    # 在語音「倒下」前 0.5 秒到後 4 秒內找尖峰（S01：試過 5 秒會抓到倒下後調整姿勢的動作）
FALL_HALF = 1.0              # 對齊後的跌倒標籤 = 尖峰前後各 1 秒
COLORS = {"empty": "#bbbbbb", "active": "#f4a261", "still": "#4a90d9", "fall": "#e63946",
          "lying": "#9b5de5", "transition": "#ffffff"}


def load_csi(path):
    t, ids, gains, amp = [], [], [], []
    with open(path, encoding="utf-8") as f:
        cols = None
        for line in f:
            if line.startswith("#"):
                continue
            if cols is None:
                cols = line.strip().split(",")
                continue
            p = line.rstrip("\n").split(",", len(cols) - 1)
            if len(p) != len(cols):
                continue
            r = dict(zip(cols, p))
            t.append(float(r["t_host"]))
            ids.append(int(r["id"]) if r["id"].isdigit() else -1)
            gains.append((r["agc_gain"], r["fft_gain"]))
            amp.append(amplitude(np.array(r["raw"].split(), dtype=np.int16)))
    return np.array(t), np.array(ids), gains, np.array(amp, dtype=np.float32)  # gains：每筆一組 (agc, fft)


def load_labels(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["t_start"], r["t_end"] = float(r["t_start"]), float(r["t_end"])
        r["bad"] = int(r["bad"])
    return rows


def rolling_mi(an, t):
    idx = range(WIN, len(an) + 1, STEP)
    mi = np.array([an[i - WIN:i].std(axis=0).mean() for i in idx])
    tm = np.array([t[i - WIN // 2] for i in idx])      # 用視窗中心的時間
    return tm, mi


def seg_mask(tm, r):
    return (tm >= r["t_start"]) & (tm < r["t_end"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    args = ap.parse_args()
    d = args.folder.rstrip("/")
    meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
    labels = load_labels(os.path.join(d, "labels.csv"))
    print(f"session {meta['session']}｜浴室 {meta['bath']}｜受試者 {','.join(meta['subjects'])}"
          + ("｜⚠ 試跑資料，不能拿來訓練" if meta.get("test") else ""))

    t, ids, gains, amp = load_csi(os.path.join(d, "csi.csv"))
    mask = valid_subcarrier_mask(amp)
    a = amp[:, mask]
    an = normalize_packets(a) * 100

    # ---- 1. 封包品質 ----
    dur = t[-1] - t[0]
    good_ids = ids[ids >= 0]
    dif = np.diff(good_ids)
    gaps = int(np.sum(dif[(dif > 1) & (dif < 1000)] - 1))
    loss = 100 * gaps / (len(good_ids) + gaps)
    pm = a.mean(axis=1)
    jump = 100 * np.mean(((pm / np.median(pm)) > 1.5) | ((pm / np.median(pm)) < 0.67))
    # 增益只看「有標籤的時間範圍」：開頭按 Enter 重開 B 之前的封包是上一次校正的增益，本來就不同、也不會拿來訓練
    t_lab0, t_lab1 = min(r["t_start"] for r in labels), max(r["t_end"] for r in labels)
    g_in = Counter(g for g, tt in zip(gains, t) if t_lab0 <= tt <= t_lab1)
    g_pre = Counter(g for g, tt in zip(gains, t) if tt < t_lab0)
    print(f"\n1. 封包：{len(t)} 筆，{dur / 60:.1f} 分鐘，{len(t) / dur:.1f} 筆/秒，掉包 {loss:.1f}%，"
          f"跳檔封包 {jump:.0f}%，增益 {sorted(g_in)}"
          + (f"（開頭重開校正前的 {sum(g_pre[g] for g in set(g_pre) - set(g_in))} 筆是 {sorted(set(g_pre) - set(g_in))}，"
             "沒有標籤、不影響）" if set(g_pre) - set(g_in) else ""))
    if len(g_in) > 1:
        print("   ⚠ 錄製期間增益不只一組：B 中途重開過（看 meta.json 的 gain_locks / unexpected_reboots）")
    if meta.get("unexpected_reboots"):
        print(f"   ⚠ 非預期重開：{meta['unexpected_reboots']}")
    bad_blocks = [f"{b['block']}({b['subject']})" for b in meta["blocks"] if b["bad"]]
    if bad_blocks:
        print(f"   作廢的區塊（不會拿來訓練）：{'、'.join(bad_blocks)}")

    tm, mi = rolling_mi(an, t)
    use = [r for r in labels if not r["bad"]]
    emp = np.concatenate([mi[seg_mask(tm, r)] for r in use if r["label"] == "empty"] or [np.array([])])
    base = float(np.median(emp)) if emp.size else float(np.percentile(mi, 10))
    print(f"   沒人時的動作指數基準：{base:.2f}" + ("" if emp.size else "（沒有 empty 標籤，用整場 10 百分位代替）"))

    # ---- 2. 各類別 ----
    print("\n2. 各類別（作廢的不算）：")
    print(f"   {'類別':<11}{'秒數':>6}{'段數':>6}{'動作指數中位數':>14}{'是沒人的幾倍':>12}")
    for lab in ["empty", "active", "still", "fall", "lying"]:
        rs = [r for r in use if r["label"] == lab]
        if not rs:
            print(f"   {lab:<11}{'—':>6}")
            continue
        sec = sum(r["t_end"] - r["t_start"] for r in rs)
        v = np.concatenate([mi[seg_mask(tm, r)] for r in rs])
        med = float(np.median(v)) if v.size else float("nan")
        print(f"   {lab:<11}{sec:6.0f}{len(rs):6d}{med:14.2f}{med / base:12.1f}")

    # ---- 3. 跌倒對齊 ----
    print("\n3. 跌倒對齊（尖峰在語音「倒下」後幾秒）：")
    aligned = [dict(r) for r in labels]
    delays, n_flag = [], 0
    for k, r in enumerate(aligned):
        r["aligned"], r["delay"] = "", ""
        if r["label"] != "fall" or r["bad"]:
            continue
        cue = labels[k]["t_start"]
        m = (tm >= cue + FALL_SEARCH[0]) & (tm <= cue + FALL_SEARCH[1])
        if not m.any():
            r["aligned"] = 0
            n_flag += 1
            print(f"   ⚠ {r['subject']} {r['detail']}：這段沒有資料")
            continue
        j = np.argmax(np.where(m, mi, -1))
        peak, t_peak = mi[j], tm[j]
        delay = t_peak - cue
        ok = peak >= 3 * base and 0 <= delay <= 4.0   # S01 實測：往後倒先蹲低，延遲常到 3.5～4 秒
        r["delay"] = f"{delay:.2f}"
        if ok:
            r["aligned"] = 1
            delays.append(delay)
            new_s, new_e = t_peak - FALL_HALF, t_peak + FALL_HALF
            prev = aligned[k - 1] if k > 0 and aligned[k - 1]["block"] == r["block"] else None
            nxt = aligned[k + 1] if k + 1 < len(aligned) and aligned[k + 1]["block"] == r["block"] else None
            if prev:
                new_s = max(new_s, prev["t_start"] + 0.5)
                prev["t_end"] = new_s
            if nxt:
                new_e = min(new_e, nxt["t_end"] - 0.5)
                nxt["t_start"] = new_e
            r["t_start"], r["t_end"] = new_s, new_e
        else:
            r["aligned"] = 0
            n_flag += 1
        print(f"   {'✓' if ok else '⚠'} {r['subject']:<4}{r['detail']:<20} 延遲 {delay:4.1f} 秒，"
              f"尖峰 {peak / base:5.1f} 倍" + ("" if ok else "  ← 看不出明顯的跌倒尖峰，檢查圖或重錄"))
    if delays:
        print(f"   平均延遲 {np.mean(delays):.2f} 秒（{len(delays)} 次對齊成功，{n_flag} 次有問題）")
    with open(os.path.join(d, "labels_aligned.csv"), "w", newline="", encoding="utf-8") as f:
        fields = list(labels[0].keys()) + ["aligned", "delay"] if labels else []
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in aligned:
            r = dict(r)
            r["t_start"], r["t_end"] = f"{r['t_start']:.3f}", f"{r['t_end']:.3f}"
            w.writerow(r)

    # ---- 4. 跌倒 vs 困難負樣本 ----
    print("\n4. 每段的尖峰高度（是沒人的幾倍）：跌倒要明顯比困難負樣本高，規則版才分得開")
    groups = {}
    for r in use:
        if r["label"] == "fall":
            key = "fall"
        elif r["detail"] in ("sit_fast", "bend_pick", "squat", "sit_floor", "get_up", "walk_dry", "walk_shower"):
            key = r["detail"]
        else:
            continue
        v = mi[seg_mask(tm, {"t_start": r["t_start"], "t_end": r["t_end"] + (1.0 if key == "fall" else 0)})]
        if v.size:
            groups.setdefault(key, []).append(v.max() / base)
    for key, v in sorted(groups.items(), key=lambda kv: -np.median(kv[1])):
        print(f"   {key:<12} {len(v):3d} 段  中位數 {np.median(v):5.1f} 倍  （範圍 {min(v):.1f}～{max(v):.1f}）")

    # ---- 5. 形狀相關 ----
    def profile(rs):
        m = np.zeros(len(t), bool)
        for r in rs:
            m |= (t >= r["t_start"]) & (t < r["t_end"])
        return an[m].mean(axis=0) if m.any() else None

    print("\n5. 平均子載波形狀和「開頭沒人」的相關係數（1 = 一模一樣）：")
    ref = profile([r for r in use if r["block"] == "empty_start" and r["label"] == "empty"])
    if ref is None:
        print("   沒有開頭沒人的資料，略過")
    else:
        items = [("結尾沒人", [r for r in use if r["block"] == "empty_end" and r["label"] == "empty"]),
                 ("站著不動", [r for r in use if r["detail"] == "stand" and r["block"] == "daily"]),
                 ("坐馬桶", [r for r in use if r["detail"] == "sit_toilet"]),
                 ("躺地（跌倒後）", [r for r in use if r["label"] == "lying"])]
        for name, rs in items:
            p = profile(rs)
            if p is not None:
                c = float(np.corrcoef(ref, p)[0, 1])
                note = ""
                if name == "結尾沒人":
                    note = "  ✓ 環境沒變" if c >= 0.95 else "  ⚠ 環境可能變了（板子被碰到？門／雜物位置？）"
                print(f"   {name:<10} {c:6.3f}{note}")

    plot(d, t, tm, mi, base, labels, aligned)


def plot(d, t, tm, mi, base, labels, aligned):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    t0 = t[0]
    row_sec = 300
    n_rows = int(np.ceil((t[-1] - t0) / row_sec))
    fig, axes = plt.subplots(n_rows, 1, figsize=(16, 2.2 * n_rows), squeeze=False)
    ymax = max(np.percentile(mi, 99.5), base * 6)
    for i, ax in enumerate(axes[:, 0]):
        lo, hi = t0 + i * row_sec, t0 + (i + 1) * row_sec
        for r in labels:
            if r["t_end"] < lo or r["t_start"] > hi or r["label"] == "transition":
                continue
            ax.axvspan(r["t_start"] - t0, r["t_end"] - t0, color=COLORS.get(r["label"], "#fff"),
                       alpha=0.35, hatch="xx" if r["bad"] else None, lw=0)
        for r in aligned:
            if r["label"] == "fall" and lo <= r["t_start"] <= hi:
                ax.axvline(r["t_start"] + FALL_HALF - t0 if r["aligned"] == 1 else r["t_start"] - t0,
                           color="#e63946", lw=1.2, ls="-" if r["aligned"] == 1 else ":")
        m = (tm >= lo) & (tm < hi)
        ax.plot(tm[m] - t0, mi[m], color="k", lw=0.6)
        ax.axhline(base, color="gray", lw=0.5, ls="--")
        ax.set_xlim(lo - t0, hi - t0)
        ax.set_ylim(0, ymax)
        ax.set_ylabel("motion %")
    axes[-1, 0].set_xlabel("seconds from start")
    handles = [Patch(color=c, alpha=0.5, label=k) for k, c in COLORS.items() if k != "transition"]
    handles.append(Patch(facecolor="white", edgecolor="k", hatch="xx", label="bad (discarded)"))
    axes[0, 0].legend(handles=handles, loc="upper right", ncol=6, fontsize=8)
    axes[0, 0].set_title(f"{os.path.basename(d)}  normalized motion index + labels  (red line = aligned fall peak)")
    fig.tight_layout()
    fig.savefig(os.path.join(d, "check.png"), dpi=90)
    plt.close(fig)

    falls = [(r, a) for r, a in zip(labels, aligned) if r["label"] == "fall" and not r["bad"]]
    if falls:
        fig, ax = plt.subplots(figsize=(9, 4.5))
        subs = sorted({r["subject"] for r, _ in falls})
        cmap = plt.get_cmap("tab10")
        for r, a in falls:
            cue = r["t_start"]
            m = (tm >= cue - 3) & (tm <= cue + 12)
            ax.plot(tm[m] - cue, mi[m] / base, color=cmap(subs.index(r["subject"]) % 10), lw=0.8,
                    alpha=0.8, ls="-" if a["aligned"] == 1 else ":")
        ax.axvline(0, color="k", lw=0.8)
        ax.axhline(1, color="gray", lw=0.5, ls="--")
        ax.set_xlabel("seconds from voice cue 'fall'")
        ax.set_ylabel("motion index / empty")
        ax.set_title(f"{len(falls)} falls (color = subject: {', '.join(subs)}; dotted = no clear peak)")
        fig.tight_layout()
        fig.savefig(os.path.join(d, "check_falls.png"), dpi=100)
        plt.close(fig)
    print(f"\n圖：{os.path.join(d, 'check.png')}、check_falls.png；訓練用標籤：labels_aligned.csv")


if __name__ == "__main__":
    main()
