"""
csi_live.py — 即時熱圖 + 動作指數
上圖：子載波 × 時間 的正規化振幅熱圖（最近 300 筆 ≈ 3 秒；每個封包先除以自己的平均振幅）
下圖：正規化動作指數（最近 50 筆、每個子載波相對振幅的標準差平均，單位 %），人一動就會升高
用法：python tools/csi_live.py -p /dev/cu.usbserial-A5069RR4
"""
import argparse
import queue
import threading
import time
from collections import deque

import numpy as np
import serial
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

from csi_common import CSIParser, amplitude, valid_subcarrier_mask, motion_index, normalize_packets

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", required=True)
ap.add_argument("-b", "--baud", type=int, default=1500000)
ap.add_argument("--window", type=int, default=300, help="熱圖顯示幾筆")
args = ap.parse_args()

q = queue.Queue()
stop = threading.Event()


def reader():
    """讀取執行緒：只負責讀序列埠和解析，不碰畫圖，避免畫圖卡住造成掉資料。"""
    ser = serial.Serial(args.port, args.baud, timeout=1)
    parser = CSIParser()
    while not stop.is_set():
        line = ser.readline().decode(errors="ignore")
        info = parser.feed(line)
        if info:
            q.put((time.time(), amplitude(info["raw"]), info["rssi"]))
    ser.close()


threading.Thread(target=reader, daemon=True).start()

buf = deque(maxlen=args.window)
mi_hist = deque(maxlen=600)
rate_count, rate_t0, rate = 0, time.time(), 0

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "PingFang TC", "Heiti TC",
                                   "Noto Sans CJK TC", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 7), gridspec_kw={"height_ratios": [2, 1]})
img = ax1.imshow(np.zeros((128, args.window)), aspect="auto", origin="lower",
                 cmap="viridis", vmin=0, vmax=40)
ax1.set_ylabel("子載波 (subcarrier)")
ax1.set_xlabel("封包 (最新在右)")
line_mi, = ax2.plot([], [])
ax2.set_ylabel("動作指數")
ax2.set_xlabel("最近約 60 秒")
title = fig.suptitle("等待資料…")
for a in (ax1, ax2):
    a.grid(alpha=0.2)


def update(_):
    global rate_count, rate_t0, rate
    n = 0
    while not q.empty():
        _, amp, rssi = q.get()
        buf.append(amp)
        n += 1
    rate_count += n
    if time.time() - rate_t0 >= 1:
        rate, rate_count, rate_t0 = rate_count, 0, time.time()
    if len(buf) < 10:
        return img, line_mi

    m = np.array(buf)                       # (時間, 子載波)
    mask = valid_subcarrier_mask(m)
    m = normalize_packets(m, mask) * 100    # 每個封包除以自己的平均振幅（去掉整包變 2 倍的干擾），單位 %
    recent = m[-50:, mask]
    mi = motion_index(recent)
    if n:
        mi_hist.append(mi)

    show = np.zeros((m.shape[1], args.window))
    show[:, -m.shape[0]:] = m.T
    img.set_data(show)
    img.set_extent((0, args.window, 0, m.shape[1]))
    ax1.set_ylim(0, m.shape[1])
    img.set_clim(np.percentile(m[:, mask], 1), max(np.percentile(m[:, mask], 1) + 1, np.percentile(m[:, mask], 99)))
    line_mi.set_data(range(len(mi_hist)), list(mi_hist))
    ax2.set_xlim(0, mi_hist.maxlen)
    ax2.set_ylim(0, max(1.0, max(mi_hist) * 1.2) if mi_hist else 1)
    dead = np.where(~mask)[0]
    title.set_text(f"{rate} 筆/秒 | 動作指數 {mi:.2f} | 有效子載波 {mask.sum()}/{m.shape[1]} "
                   f"| 保護頻帶(恆為0) {len(dead)} 個")
    return img, line_mi


ani = FuncAnimation(fig, update, interval=100, cache_frame_data=False)
plt.tight_layout()
try:
    plt.show()
finally:
    stop.set()
