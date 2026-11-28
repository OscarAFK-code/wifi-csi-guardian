"""
analyze.py — 分析錄好的 CSV：封包率、掉包率、動作指數統計，並畫圖
用法：
  python analyze.py data/raw/20261125/*.csv
輸出：
  - 終端機印出比較表（可直接貼進 progress.md）
  - 每個檔案旁邊產生同名 .png（熱圖 + 動作指數曲線）
"""
import argparse
import glob
import os

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from csi_common import amplitude, valid_subcarrier_mask, unwrap_us, normalize_packets

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "PingFang TC", "Heiti TC",
                                   "Noto Sans CJK TC", "Arial Unicode MS", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

ap = argparse.ArgumentParser()
ap.add_argument("files", nargs="+")
ap.add_argument("--win", type=int, default=50, help="動作指數的滑動視窗筆數")
args = ap.parse_args()

files = sorted({p for pat in args.files for p in glob.glob(pat)})


def load(path):
    """讀 csi_logger 的 CSV。依表頭欄位名稱讀取，新舊格式都支援。回傳 t, local_ts, rssi, amp"""
    t, ts, rssi, amps, ids = [], [], [], [], []
    cols = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                continue
            if cols is None:
                cols = line.strip().split(",")
                continue
            parts = line.rstrip("\n").split(",", len(cols) - 1)
            if len(parts) < len(cols):
                continue
            d = dict(zip(cols, parts))
            raw = np.array(d["raw"].split(), dtype=np.int16)
            if raw.size < 128:
                continue
            t.append(float(d["t_host"]))
            ts.append(int(d["local_ts"]) if d["local_ts"] not in ("None", "") else -1)
            rssi.append(int(d["rssi"]) if d["rssi"].lstrip("-").isdigit() else np.nan)
            amps.append(amplitude(raw))
            ids.append(int(d["id"]) if d.get("id", "").isdigit() else -1)  # 新格式才有 id（A 的流水號）
    return np.array(t), np.array(ts), np.array(rssi, dtype=float), np.array(amps), np.array(ids)


def rolling_motion(amp, win):
    """每個時間點：前 win 筆、每個子載波的標準差，取平均。"""
    n = amp.shape[0]
    out = np.full(n, np.nan)
    for i in range(win, n + 1, 5):     # 每 5 筆算一次即可
        out[i - 1] = amp[i - win:i].std(axis=0).mean()
    idx = np.where(~np.isnan(out))[0]
    return idx, out[idx]


# 動作指數有兩種：
#   正規化（主要看這個）：每個封包先除以自己的平均振幅（csi_common.normalize_packets），×100 → 單位是「%」
#   原始：直接用振幅算，會被「整包變 2 倍」的封包干擾，只留著對照
print(f"{'情境':<26}{'筆數':>6}{'筆/秒':>7}{'掉包%':>6}  {'正規化動作指數':>8}{'(95%)':>7}  {'原始動作指數':>7}{'(95%)':>7}{'RSSI':>6}")
print("-" * 92)
for path in files:
    t, ts, rssi_arr, amp, ids = load(path)
    if len(t) < args.win + 10:
        print(f"{os.path.basename(path):<32}  資料太少，跳過")
        continue
    mask = valid_subcarrier_mask(amp)
    a = amp[:, mask]
    dur = t[-1] - t[0]
    rate = len(t) / dur if dur > 0 else 0

    loss = float("nan")
    if (ids >= 0).all() and (np.diff(ids) > 0).all():
        # 新格式：用 A 的流水號算，最準
        loss = 100.0 * (1 - len(ids) / (ids[-1] - ids[0] + 1))
    elif (ts >= 0).all():
        # 舊格式：用板子時間戳的間隔估計
        us = unwrap_us(ts)
        dt = np.diff(us)
        med = np.median(dt)
        if (dt <= 0).any():          # 板子中途重開，時間戳不連續，無法估掉包
            med = 0
        if med > 0:
            expected = (us[-1] - us[0]) / med + 1
            loss = min(100.0, max(0.0, 1 - len(us) / expected) * 100)

    an = normalize_packets(a) * 100            # 相對振幅（%），去掉整包縮放
    idx, mi_raw = rolling_motion(a, args.win)
    idx, mi = rolling_motion(an, args.win)
    with open(path, encoding="utf-8") as f:
        first = f.readline()
    rssi = np.nanmedian(rssi_arr) if np.isfinite(rssi_arr).any() else float("nan")

    name = os.path.splitext(os.path.basename(path))[0]
    print(f"{name:<26}{len(t):>6}{rate:>7.1f}{loss:>6.1f}  {np.median(mi):>8.2f}{np.percentile(mi, 95):>7.2f}"
          f"  {np.median(mi_raw):>7.2f}{np.percentile(mi_raw, 95):>7.2f}{rssi:>6.0f}")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 6), sharex=True,
                                   gridspec_kw={"height_ratios": [2, 1]})
    tt = t - t[0]
    ax1.imshow(an.T, aspect="auto", origin="lower", cmap="viridis",
               extent=[0, tt[-1], 0, an.shape[1]],
               vmin=np.percentile(an, 1), vmax=np.percentile(an, 99))
    ax1.set_ylabel("有效子載波（正規化振幅）")
    ax1.set_title(f"{name}   {first.strip('# ').strip()}", fontsize=9)
    ax2.plot(tt[idx], mi)
    ax2.set_ylabel("正規化動作指數")
    ax2.set_xlabel("秒")
    ax2.grid(alpha=0.3)
    plt.tight_layout()
    png = os.path.splitext(path)[0] + ".png"
    plt.savefig(png, dpi=120)
    plt.close(fig)

print("\n圖已存在各 CSV 旁邊（同名 .png）")
