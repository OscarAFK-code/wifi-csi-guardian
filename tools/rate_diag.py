"""
rate_diag.py — 封包率診斷：A 送了幾筆、B 收到幾筆、序列埠用了多少頻寬
原理：CSI_DATA 的 id 欄位是 A（發射端）的封包流水號，local_timestamp 是 B 的微秒時鐘。
      流水號跳號 = B 漏收；比較序列埠位元組/秒和 baud 上限，就知道瓶頸是不是序列埠。
用法：
  python tools/rate_diag.py -p /dev/cu.usbserial-A5069RR4                 # csi_recv_custom（1500000 baud）
  python tools/rate_diag.py -p /dev/cu.usbserial-A5069RR4 -b 921600       # 官方 csi_recv
  python tools/rate_diag.py -p ... -t 30 --save data/raw/20261128/diag.bin  # 錄 30 秒並存原始位元組
"""
import argparse
import collections
import os
import statistics as st
import time

import serial
from csi_common import CSIParser

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", default="/dev/cu.usbserial-A5069RR4")
ap.add_argument("-b", "--baud", type=int, default=1500000)
ap.add_argument("-t", "--seconds", type=float, default=10)
ap.add_argument("--save", default="", help="把原始位元組存成檔案（之後可重新分析）")
ap.add_argument("--load", default="", help="改成分析 --save 存下來的檔案，不讀序列埠（要配合錄的時候的 -b）")
args = ap.parse_args()

if args.load:
    buf = open(args.load, "rb").read()
    dur = None  # 用 B 的時鐘算
else:
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    buf = bytearray()
    print(f"錄 {args.seconds:.0f} 秒（{args.baud} baud）…")
    t0 = time.time()
    while time.time() - t0 < args.seconds:
        buf += ser.read(16384)
    dur = time.time() - t0
    ser.close()
if args.save and not args.load:
    os.makedirs(os.path.dirname(args.save) or ".", exist_ok=True)
    open(args.save, "wb").write(buf)
    print(f"原始位元組已存到 {args.save}")

lines = buf.split(b"\n")[1:-1]  # 丟掉頭尾可能不完整的行
parser = CSIParser()
recs, csi_bytes, gain_bytes, bad = [], [], [], 0
for l in lines:
    s = l.decode(errors="ignore")
    if "compensate_gain" in s:
        gain_bytes.append(len(l) + 1)
    info = parser.feed(s)
    if info:
        recs.append(info)
        csi_bytes.append(len(l) + 1)
    elif s.startswith("CSI_DATA"):
        bad += 1

if dur is None:
    tss = [r["local_timestamp"] for r in recs if r["local_timestamp"] is not None]
    dur = (tss[-1] - tss[0]) / 1e6 * len(buf) / max(1, sum(csi_bytes) + sum(gain_bytes)) if len(tss) > 1 else 1.0
limit = args.baud / 10  # 8N1：每個位元組 10 個 bit
print(f"\n序列埠用量 {len(buf) / dur / 1000:.1f} KB/s{'（--load 估計值）' if args.load else ''}（{args.baud} baud 上限約 {limit / 1000:.1f} KB/s，"
      f"用了 {100 * len(buf) / dur / limit:.0f}%）")
per_rec = (sum(csi_bytes) + sum(gain_bytes)) / max(1, len(csi_bytes))
print(f"CSI 行 {len(csi_bytes)}（平均 {st.mean(csi_bytes) if csi_bytes else 0:.0f} B）  "
      f"gain 行 {len(gain_bytes)}（平均 {st.mean(gain_bytes) if gain_bytes else 0:.0f} B）  壞行 {bad}  "
      f"→ 每筆約 {per_rec:.0f} B，序列埠最多可送 {limit / max(1, per_rec):.0f} 筆/秒")
# 亂碼檢查：CSI 輸出全是 ASCII，出現 >127 的位元組代表傳輸有位元錯誤（例如 baud 兩端對不上）
# 只算完整的行：剛開序列埠時第一段不完整的資料本來就可能有雜訊
body = sum(len(l) + 1 for l in lines)
nonascii = sum(1 for l in lines for b in l if b > 127)
print(f"完整行中的非 ASCII 位元組 {nonascii}（{100 * nonascii / max(1, body):.3f}%）"
      f"{'  ⚠ 有亂碼，檢查 baud 是否和韌體一致' if nonascii else '  → 沒有亂碼'}")

recs = [r for r in recs if r["id"] is not None and r["local_timestamp"] is not None]
if len(recs) < 3:
    raise SystemExit("收到的 CSI 太少，無法分析（檢查 A 是否有電、baud 是否和韌體一致）")
ids = [r["id"] for r in recs]
ts = [r["local_timestamp"] for r in recs]
span = (ts[-1] - ts[0]) / 1e6
sent = ids[-1] - ids[0] + 1
print(f"\nA 發送 {sent / span:.1f} 筆/秒（流水號 {ids[0]} → {ids[-1]}）")
print(f"B 收到 {len(recs) / span:.1f} 筆/秒，遺失 {sent - len(recs)} 筆 = {100 * (sent - len(recs)) / sent:.1f}%")
gaps = collections.Counter(b - a for a, b in zip(ids, ids[1:]))
print("流水號間隔（1 = 沒漏，2 = 漏 1 筆…）：", dict(sorted(gaps.items())[:8]))
dts = [(b - a) / 1000 for a, b in zip(ts, ts[1:])]
print("B 收到的時間間隔（ms，5 ms 一格）：",
      dict(sorted(collections.Counter(min(int(d // 5) * 5, 60) for d in dts).items())))
print(f"陣列長度：{dict(collections.Counter(r['raw'].size for r in recs))}")
agc = collections.Counter(r["agc_gain"] for r in recs)
fft = collections.Counter(r["fft_gain"] for r in recs)
print(f"AGC 出現的值：{dict(agc.most_common(6))}  FFT：{dict(fft.most_common(6))}"
      f"  → {'增益固定' if len(agc) == 1 and len(fft) == 1 else '增益有變動'}")

print("\n 秒   收到  A送  遺失%  RSSI")
bins = collections.defaultdict(list)
for r in recs:
    bins[int((r["local_timestamp"] - ts[0]) // 1_000_000)].append(r)
for s, v in sorted(bins.items()):
    if len(v) < 2:
        continue
    n = v[-1]["id"] - v[0]["id"] + 1
    print(f"{s:3d}  {len(v):4d}  {n:4d}  {100 * (n - len(v)) / n:5.1f}  {st.mean(r['rssi'] for r in v):6.1f}")
