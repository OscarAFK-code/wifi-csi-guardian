"""
csi_rate.py — 確認接收端有沒有正常吐 CSI、每秒幾筆
用法：python csi_rate.py -p COM5          (Windows)
      python csi_rate.py -p /dev/cu.usbserial-0001   (Mac)
Ctrl+C 結束
"""
import argparse
import time
import serial
from csi_common import CSIParser, amplitude

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", required=True)
ap.add_argument("-b", "--baud", type=int, default=921600)
args = ap.parse_args()

ser = serial.Serial(args.port, args.baud, timeout=1)
parser = CSIParser()
ok = bad = 0
t0 = time.time()
print("讀取中…（Ctrl+C 結束）")
try:
    while True:
        line = ser.readline().decode(errors="ignore")
        if line.startswith("CSI_DATA"):
            info = parser.feed(line)
            if info:
                ok += 1
                last = info
            else:
                bad += 1
        else:
            parser.feed(line)  # 可能是表頭
        if time.time() - t0 >= 1.0:
            if ok:
                amp = amplitude(last["raw"])
                print(f"{ok:4d} 筆/秒  壞行 {bad:3d}  陣列長度 {last['raw'].size}  "
                      f"len={last['len']}  RSSI={last['rssi']}  子載波 {amp.size}({'HT-LTF' if last['raw'].size >= 384 else 'LLTF'})  AGC={last['agc_gain']}  "
                      f"表頭{'已抓到' if parser.header else '未抓到(按板子 RST 重開可看到)'}")
            else:
                print(f"   0 筆/秒  壞行 {bad}  —— 沒收到 CSI，檢查發射端是否在跑、序列埠是否正確")
            ok = bad = 0
            t0 = time.time()
except KeyboardInterrupt:
    pass
finally:
    ser.close()
