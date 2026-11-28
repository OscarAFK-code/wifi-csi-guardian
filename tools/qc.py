"""
qc.py — 每錄完一項就快速檢查品質，並和 b01（沒人）比較，決定要不要重錄
用法：
  python tools/qc.py data/raw/20261128/b02_walk_dry.csv
  python tools/qc.py data/raw/20261128/b0*.csv --base data/raw/20261128/b01_empty.csv
檢查：筆數/秒、掉包（A 的流水號）、2 倍封包比例、增益是否固定、正規化動作指數和 b01 的倍數、每 4 秒的變化
"""
import argparse
import glob
import os

import numpy as np
from csi_common import amplitude, valid_subcarrier_mask, normalize_packets

# 每一項預期的樣子（和 b01 沒人比）
EXPECT = {
    "b01": ("沒人（基準）", None),
    "b02": ("乾區走動", 2.0),
    "b03": ("淋浴區走動", 2.0),
    "b04": ("站著不動", None),
    "b05": ("坐馬桶滑手機", None),
    "b06": ("坐下/站起來", "p95"),   # 動作只發生在轉換的 1～2 秒，中位數會被靜止時段拉低，改看 95 百分位
    "b07": ("坐地→躺下→不動→起來", None),
    "b08": ("躺著不動", None),
    "b09": ("沒人（重錄）", "≈1"),
    "b10": ("乾區走動（重錄）", 2.0),
}
BARS = "▁▂▃▄▅▆▇█"


def load(path):
    rows, cols = [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                continue
            if cols is None:
                cols = line.strip().split(",")
                continue
            parts = line.rstrip("\n").split(",", len(cols) - 1)
            if len(parts) == len(cols):
                rows.append(dict(zip(cols, parts)))
    t = np.array([float(r["t_host"]) for r in rows])
    ids = np.array([int(r["id"]) if r.get("id", "").isdigit() else -1 for r in rows])
    gain = [(r["agc_gain"], r["fft_gain"]) for r in rows]
    amp = np.array([amplitude(np.array(r["raw"].split(), dtype=np.int16)) for r in rows])
    return t, ids, gain, amp


def rolling_mi(an, win=50, step=5):
    return np.array([an[i - win:i].std(axis=0).mean() for i in range(win, len(an) + 1, step)])


def check(path, base_mi):
    t, ids, gain, amp = load(path)
    name = os.path.splitext(os.path.basename(path))[0]
    if len(t) < 200:
        print(f"✗ {name}：只有 {len(t)} 筆，太少 → 重錄")
        return None
    mask = valid_subcarrier_mask(amp)
    a = amp[:, mask]
    an = normalize_packets(a) * 100
    dur = t[-1] - t[0]
    loss = 100 * (1 - len(ids) / (ids[-1] - ids[0] + 1)) if (ids >= 0).all() and (np.diff(ids) > 0).all() else float("nan")
    pm = a.mean(axis=1)
    # 「跳檔」封包：整包振幅是中位數的 2 倍或 1/2（接收端內部縮放在兩個檔位間切換，兩個方向都算）
    r = pm / np.median(pm)
    double = 100 * ((r > 1.5) | (r < 0.67)).mean()
    gains = sorted(set(gain))
    mi = rolling_mi(an)
    med, p95 = np.median(mi), np.percentile(mi, 95)

    problems = []
    if len(t) / dur < 70:
        problems.append("筆數偏低（A 的行動電源？）")
    if loss > 5:
        problems.append(f"掉包 {loss:.1f}% 偏高（附近有串流/干擾？）")
    if double > 2:
        problems.append(f"跳檔封包 {double:.0f}%（整包振幅 ×2 或 ×½；分析時正規化會消掉，只是記錄）")
    if len(gains) > 1:
        problems.append(f"增益變了 {gains} → B 重開過，先跑 b_reset.py 再重錄")

    print(f"{'⚠' if problems else '✓'} {name}：{len(t)} 筆，{len(t) / dur:.1f} 筆/秒，掉包 {loss:.1f}%，"
          f"跳檔封包 {double:.0f}%，增益 {'/'.join(gains[0])}{'（有變！）' if len(gains) > 1 else ''}")
    key = name[:3]
    label, need = EXPECT.get(key, (name, None))
    ratio = med / base_mi if base_mi else float("nan")
    line = f"   {label}：正規化動作指數 {med:.2f}（95%: {p95:.2f}），是 b01 的 {ratio:.1f} 倍"
    if isinstance(need, float):
        line += f"  {'✅' if ratio >= need else '❌'}（要 ≥ {need:.0f} 倍）"
    elif need == "p95":
        r95 = p95 / base_mi if base_mi else float("nan")
        line += f"；95 百分位是 b01 的 {r95:.1f} 倍  {'✅' if r95 >= 2 else '❌'}（短暫動作看 95 百分位，要 ≥ 2 倍）"
    elif need == "≈1":
        line += f"  {'✅' if 0.7 <= ratio <= 1.4 else '❌'}（要接近 1 倍）"
    print(line)
    # 每 4 秒一格的動作指數，看動作有沒有在錄製期間發生（例如人太晚進去、太早出來）
    per = max(1, int(4 * len(t) / dur / 5))
    blocks = [mi[i:i + per].mean() for i in range(0, len(mi), per)]
    hi = max(max(blocks), base_mi * 3 if base_mi else 1)
    spark = "".join(BARS[min(7, int(b / hi * 7.99))] for b in blocks)
    print(f"   每 4 秒：{spark}  （{' '.join(f'{b:.1f}' for b in blocks)}）")
    for p in problems:
        print(f"   ⚠ {p}")
    return med


ap = argparse.ArgumentParser()
ap.add_argument("files", nargs="+")
ap.add_argument("--base", default="", help="b01（沒人）的 CSV；不給就自動找同資料夾的 b01_empty.csv")
args = ap.parse_args()

files = sorted({p for pat in args.files for p in glob.glob(pat)})
base = args.base or os.path.join(os.path.dirname(files[0]), "b01_empty.csv")
base_mi = None
if os.path.exists(base):
    _, _, _, amp = load(base)
    a = amp[:, valid_subcarrier_mask(amp)]
    base_mi = float(np.median(rolling_mi(normalize_packets(a) * 100)))
    print(f"基準 b01：正規化動作指數 {base_mi:.2f}（{os.path.basename(base)}）\n")
for p in files:
    check(p, base_mi)
