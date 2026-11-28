"""
csi_rate.py — 確認接收端有沒有正常吐 CSI、每秒幾筆
用法：python csi_rate.py -p /dev/cu.usbserial-A5069RR4            （csi_recv_custom，2000000 baud）
      python csi_rate.py -p /dev/cu.usbserial-A5069RR4 -b 921600  （官方 csi_recv）
Ctrl+C 結束
"""
import argparse
import time
import serial
from csi_common import CSIParser, amplitude

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", required=True)
ap.add_argument("-b", "--baud", type=int, default=2000000)
args = ap.parse_args()

ser = serial.Serial(args.port, args.baud, timeout=1)
parser = CSIParser()
ok = bad = 0
first_id = None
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
                if first_id is None:
                    first_id = info["id"]
            else:
                bad += 1
        else:
            parser.feed(line)  # 可能是表頭
        if time.time() - t0 >= 1.0:
            if ok:
                amp = amplitude(last["raw"])
                seg = "LLTF" if last["raw"].size not in (256, 384) else "HT-LTF"
                # id = A 的封包流水號 → 這一秒 A 送了幾筆、B 漏了幾筆
                sent = (last["id"] - first_id + 1) if (last["id"] is not None and first_id is not None) else None
                loss = f"遺失 {100 * (sent - ok) / sent:4.1f}%" if sent and sent >= ok else "遺失  ?  "
                print(f"{ok:4d} 筆/秒  {loss}  壞行 {bad:3d}  陣列長度 {last['raw'].size}  "
                      f"RSSI={last['rssi']}  子載波 {amp.size}({seg})  AGC={last['agc_gain']}  FFT={last['fft_gain']}  "
                      f"表頭{'已抓到' if parser.header else '用備用表頭'}")
            else:
                print(f"   0 筆/秒  壞行 {bad}  —— 沒收到 CSI，檢查發射端是否在跑、序列埠是否正確")
            ok = bad = 0
            first_id = None
            t0 = time.time()
except KeyboardInterrupt:
    pass
finally:
    ser.close()
