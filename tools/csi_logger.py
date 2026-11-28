"""
csi_logger.py — 錄一段 CSI 存成 CSV（一個情境一個檔）
用法：
  python csi_logger.py -p COM5 -n bath_empty_door_closed -t 60
  → 倒數 5 秒（讓人就定位）後錄 60 秒，存到 data/raw/<日期>/bath_empty_door_closed.csv
CSV 欄位：t_host(電腦時間,秒), local_ts(板子時間,微秒), id(A 的流水號), rssi, agc_gain, fft_gain, comp_gain, raw(原始 int 陣列，空白分隔)
存原始陣列而不是振幅，之後想改用其他段或相位都還能重算。
"""
import argparse
import os
import time
from datetime import datetime

import serial
from csi_common import CSIParser

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", required=True)
ap.add_argument("-b", "--baud", type=int, default=1500000)
ap.add_argument("-n", "--name", required=True, help="情境名稱，會變成檔名")
ap.add_argument("-t", "--seconds", type=float, default=60)
ap.add_argument("--delay", type=float, default=5, help="開始前倒數秒數")
ap.add_argument("--note", default="", help="備註（擺位、門開關、誰在場…）")
args = ap.parse_args()

day = datetime.now().strftime("%Y%m%d")
out_dir = os.path.join("data", "raw", day)
os.makedirs(out_dir, exist_ok=True)
path = os.path.join(out_dir, f"{args.name}.csv")
if os.path.exists(path):
    path = os.path.join(out_dir, f"{args.name}_{datetime.now():%H%M%S}.csv")

ser = serial.Serial(args.port, args.baud, timeout=0.2)
parser = CSIParser()
# 倒數期間持續讀序列埠：資料丟掉，但表頭會被 parser 記住（倒數時按 B 的 RST 即可抓到）
t_cd = time.time()
while time.time() - t_cd < args.delay:
    left = args.delay - (time.time() - t_cd)
    hdr = "表頭✓" if parser.header else "表頭✗(現在按一下 B 的 RST)"
    print(f"\r{left:4.1f} 秒後開始錄製「{args.name}」  {hdr}   ", end="", flush=True)
    parser.feed(ser.readline().decode(errors="ignore"))
print("\n● 錄製中")
ser.timeout = 1
rows, n_ok, n_bad = [], 0, 0
t_start = time.time()
last_print = t_start
with open(path, "w", encoding="utf-8") as f:
    f.write(f"# name={args.name} note={args.note} start={datetime.now().isoformat()}\n")
    f.write("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n")
    while time.time() - t_start < args.seconds:
        try:
            line = ser.readline().decode(errors="ignore")
        except serial.SerialException:
            print("\n⚠ 序列埠中斷（板子被拔掉或被別的程式占用），已存下目前資料")
            break
        if "gain locked" in line or "ESP-ROM" in line:
            print("\n⚠ B 重新開機了（增益重新校正），這段資料前後不一致，建議重錄（先跑 tools/b_reset.py）")
        info = parser.feed(line)
        if info:
            rows.append(f"{time.time():.4f},{info['local_timestamp']},{info['id']},{info['rssi']},"
                        f"{info['agc_gain']},{info['fft_gain']},{info['comp_gain']},"
                        f"{' '.join(map(str, info['raw']))}\n")
            n_ok += 1
        elif line.startswith("CSI_DATA"):
            n_bad += 1
        if len(rows) >= 200:          # 緩衝寫入，不要每行都寫硬碟
            f.writelines(rows)
            rows.clear()
        now = time.time()
        if now - last_print >= 1:
            el = now - t_start
            print(f"\r  {el:5.1f}/{args.seconds:.0f} 秒  共 {n_ok} 筆  平均 {n_ok / el:5.1f} 筆/秒  壞行 {n_bad}",
                  end="", flush=True)
            last_print = now
    f.writelines(rows)
ser.close()
# 沒抓到表頭也沒關係：csi_common 會依欄位數自動套用備用表頭（不要為了表頭去按 RST，會重新校正增益）
print("\a")  # 嗶一聲提示結束
el = max(time.time() - t_start, 1e-6)
print(f"✓ 完成：{path}\n  {n_ok} 筆，平均 {n_ok / el:.1f} 筆/秒，壞行 {n_bad}")
