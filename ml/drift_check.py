"""
drift_check.py — 錄新 session 之前的檢查：現在「沒人的浴室」和參考 session（S01）還一不一樣？
比喻：考試前先校正磅秤——秤空盤子，讀數要和上次一樣，不然後面量的都會偏。
用法（浴室沒人時先錄一段，例如 csi_logger.py -n preS02_empty -t 90）：
  python ml/drift_check.py data/raw/20261201/preS02_empty.csv --ref S01
看兩件事：
  1. 形狀：沒人時 114 個子載波的平均振幅形狀，和 S01 的校正（最安靜的 20 秒）比相關係數
     → < 0.95 代表板子／門／雜物被動過（S01 內部：結尾沒人 vs 校正、站著的人 vs 校正，當作參考尺度）
  2. 波動：沒人時的動作指數（0.5 秒視窗，和模型同樣的平滑 10 點），和 S01 校正值比
     → 波動大，代表有干擾（人在門外走動、別的 WiFi、板子沒放穩），跌倒候選的門檻會被抬高或誤報變多
輸出：終端機表格 + 圖（和 csv 同資料夾，<檔名>_drift.png）
"""
import argparse
import os

import numpy as np

from dataset import FS, ROOT, _span, calibration, load_session, mi_track
from prep import amp_norm, causal_smooth, load_csv, motion_index, segments, to_grid

SMOOTH = 10        # 和 train_rf / rule_baseline 一樣
CORR_OK = 0.95
MI_OK = (0.67, 1.5)   # 沒人時的動作指數 ÷ S01 校正值，在這個範圍內算「波動正常」


def load_empty(path):
    d = load_csv(path)
    segs = segments(d["lts"], d["agc"], d["fft"])
    if not segs:
        raise SystemExit("沒有夠長的資料（至少 10 秒、中間沒重開）")
    a, b = max(segs, key=lambda se: se[1] - se[0])
    t, x, ok, _ = to_grid(d["th"][a:b], d["lts"][a:b], amp_norm(d["raw"][a:b]))
    x = causal_smooth(x, SMOOTH)
    idx, mi = motion_index(x, int(0.5 * FS), FS // 10)
    gains = sorted(set(zip(d["agc"][a:b].tolist(), d["fft"][a:b].tolist())))
    return t, x, t[idx], mi, gains, len(d["th"])


def quietest(t, x, tm, mi, sec=20.0, step=5.0):
    """和 dataset.calibration 一樣：挑動作指數中位數最小的連續 sec 秒"""
    best = None
    for a in np.arange(t[0] + 1.0, t[-1] - sec + 1e-6, step):   # 前 1 秒是平滑暖機，不用
        m = (tm >= a) & (tm < a + sec)
        if m.sum() and (best is None or np.median(mi[m]) < best[1]):
            best = (a, float(np.median(mi[m])))
    a = best[0]
    return x[_span(t, a, a + sec)].mean(axis=0), a, best[1]


def corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--ref", default="S01")
    args = ap.parse_args()

    t, x, tm, mi, gains, n = load_empty(args.csv)
    prof, q0, q_mi = quietest(t, x, tm, mi)
    dur = t[-1] - t[0]

    s = load_session(args.ref, smooth=SMOOTH)
    cal = calibration(s)
    stm, smi = mi_track(s)

    def ref_profile(cond):
        m = np.zeros(len(s.t), bool)
        for r in s.rows:
            if not r["bad"] and cond(r):
                m |= (s.t >= r["t_start"]) & (s.t < r["t_end"])
        return s.x[m].mean(axis=0) if m.any() else None

    def ref_mi(cond):
        m = np.zeros(len(stm), bool)
        for r in s.rows:
            if not r["bad"] and cond(r):
                m |= (stm >= r["t_start"]) & (stm < r["t_end"])
        return smi[m]

    print(f"新錄的沒人資料：{os.path.relpath(args.csv, ROOT)}｜{n} 筆、{dur:.0f} 秒、增益 {gains}")
    print(f"參考：{s.name}（校正 = 開頭沒人裡最安靜的 20 秒，動作指數 {cal.mi:.3f}）\n")

    print("1. 形狀（114 個子載波的平均振幅）和 S01 校正的相關係數（1 = 一模一樣）")
    rows = [("★ 現在沒人（最安靜 20 秒）", prof), ("  現在沒人（整段）", x[int(FS):].mean(axis=0))]
    refs = [("  參考：S01 結尾沒人", lambda r: r["block"] == "empty_end" and r["label"] == "empty"),
            ("  參考：S01 站著不動的人", lambda r: r["detail"] == "stand" and r["block"] == "daily"),
            ("  參考：S01 坐馬桶", lambda r: r["detail"] == "sit_toilet"),
            ("  參考：S01 躺地", lambda r: r["label"] == "lying")]
    for name, cond in refs:
        p = ref_profile(cond)
        if p is not None:
            rows.append((name, p))
    for name, p in rows:
        diff = np.abs(p - cal.profile)
        print(f"   {name:<22} 相關 {corr(p, cal.profile):6.3f}   子載波差異 平均 {diff.mean():5.2f}%  最大 {diff.max():5.2f}%")
    # S01 開頭（校正）可能被門外的人影響（開頭動作指數偏高），所以也和「結尾沒人」比，取比較像的那個
    end = ref_profile(lambda r: r["block"] == "empty_end" and r["label"] == "empty")
    c_cal = corr(prof, cal.profile)
    c_end = corr(prof, end) if end is not None else float("nan")
    print(f"   ★ 現在沒人 vs S01 結尾沒人：相關 {c_end:.3f}")
    c_now = max(c_cal, c_end if end is not None else c_cal)

    print("\n2. 波動（沒人時的動作指數，0.5 秒視窗；和 S01 校正值的倍數）")
    m = tm >= t[0] + 1.0
    v = mi[m]
    e_start = ref_mi(lambda r: r["block"] == "empty_start" and r["label"] == "empty")
    e_end = ref_mi(lambda r: r["block"] == "empty_end" and r["label"] == "empty")
    print(f"   {'':<22} {'中位數':>8} {'95百分位':>8} {'最大':>8}")
    for name, w in (("★ 現在沒人（整段）", v), ("  S01 開頭沒人", e_start), ("  S01 結尾沒人", e_end)):
        print(f"   {name:<22} {np.median(w) / cal.mi:7.2f}倍 {np.percentile(w, 95) / cal.mi:7.2f}倍 {w.max() / cal.mi:7.2f}倍")
    print(f"   現在最安靜 20 秒：{q_mi / cal.mi:.2f} 倍（S01 校正 = 1.00）")
    print("   每 10 秒的中位數：", " ".join(f"{np.median(v[(tm[m] >= a) & (tm[m] < a + 10)]) / cal.mi:.2f}"
                                 for a in np.arange(t[0] + 1.0, t[-1] - 5, 10.0)))
    r_mi = float(np.median(v) / cal.mi)
    spikes = int(np.sum(np.diff((v >= 3.5 * cal.mi).astype(int)) == 1))
    print(f"   超過跌倒候選門檻（3.5 倍）的次數：{spikes}（沒人時應該是 0）")

    ok_shape = c_now >= CORR_OK
    ok_mi = MI_OK[0] <= r_mi <= MI_OK[1] and spikes == 0
    print("\n結論：")
    print(f"   形狀 {'✅' if ok_shape else '⚠'} 相關 {c_now:.3f}（標準 ≥ {CORR_OK}）"
          + ("" if ok_shape else " → 板子、門或雜物可能被動過"))
    print(f"   波動 {'✅' if ok_mi else '⚠'} {r_mi:.2f} 倍、候選尖峰 {spikes} 次（標準 {MI_OK[0]}～{MI_OK[1]} 倍、0 次）"
          + ("" if ok_mi else " → 有干擾或環境變了"))
    plot(args.csv, t, tm, mi, prof, cal, s, stm, smi, e_start, q0)


def plot(path, t, tm, mi, prof, cal, s, stm, smi, e_start, q0):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(14, 4.6))
    ax = axes[0]
    ax.plot(cal.profile, "k-", lw=2, label="S01 校正（沒人）")
    ax.plot(prof, "-", color="#2a9d8f", lw=1.5, label=f"現在沒人（相關 {corr(prof, cal.profile):.3f}）")
    ax.set_xlabel("有效子載波（114 個）")
    ax.set_ylabel("振幅（每封包正規化，%）")
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3)
    ax.set_title("形狀：沒人時的子載波振幅")
    ax = axes[1]
    m = tm >= t[0] + 1.0
    ax.plot(tm[m] - t[0], mi[m] / cal.mi, color="#2a9d8f", lw=1, label="現在沒人")
    r = next(r for r in s.rows if r["block"] == "empty_start" and r["label"] == "empty" and not r["bad"])
    k = (stm >= r["t_start"]) & (stm < r["t_end"])
    ax.plot(stm[k] - r["t_start"], smi[k] / cal.mi, color="#6c757d", lw=1, alpha=0.7, label="S01 開頭沒人")
    ax.axhline(1, color="k", lw=0.8)
    ax.axhline(3.5, color="#e76f51", ls="--", lw=1, label="跌倒候選門檻 3.5 倍")
    ax.axvspan(q0 - t[0], q0 - t[0] + 20, color="#2a9d8f", alpha=0.1, label="現在最安靜 20 秒")
    ax.set_yscale("log")
    ax.set_xlabel("秒")
    ax.set_ylabel("動作指數 ÷ S01 校正值")
    ax.legend(fontsize=8, loc="upper right")
    ax.grid(alpha=0.3)
    ax.set_title("波動：沒人時的動作指數")
    fig.suptitle(f"錄製前檢查｜{os.path.basename(path)} vs {s.name}")
    fig.tight_layout()
    out = os.path.splitext(path)[0] + "_drift.png"
    fig.savefig(out, dpi=110)
    print(f"\n圖存到 {os.path.relpath(out, ROOT)}")


if __name__ == "__main__":
    main()
