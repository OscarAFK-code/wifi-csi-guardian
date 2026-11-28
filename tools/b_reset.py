"""
b_reset.py — 從 Mac 遠端重開 B（接收端），讓它在「浴室沒人」的狀態下校正並鎖定增益
原理：USB 轉序列晶片的 RTS 腳接到 ESP32 的 EN（重開腳），拉一下就等於按 RST，不用碰板子。
      B 開機後用前 100 筆（約 1 秒）算增益中位數再鎖定，會印出「gain locked: agc_gain X, fft_gain Y」。
用法（所有人離開浴室、門關好以後，在門外的 Mac 上執行）：
  python tools/b_reset.py                      # 立刻重開
  python tools/b_reset.py --delay 15           # 15 秒後才重開（給自己時間走出浴室、關門）
  python tools/b_reset.py --note "session1 下午"
結果會附加到 data/raw/<日期>/gain_lock.log，每個 session 的增益基準都查得到。
注意：只有「重開」才會重新校正；開序列埠、跑其他工具都不會重開 B（2026/11/28 實測）。
      拔 USB、按 RST、燒錄、Mac 睡眠斷電，都會讓 B 重開 → 要重新跑這支。
"""
import argparse
import os
import re
import shutil
import subprocess
import time
from datetime import datetime

import serial

ap = argparse.ArgumentParser()
ap.add_argument("-p", "--port", default="/dev/cu.usbserial-A5069RR4")
ap.add_argument("-b", "--baud", type=int, default=1500000)
ap.add_argument("--delay", type=int, default=0, help="幾秒後才重開（用語音倒數）")
ap.add_argument("--note", default="", help="寫進 gain_lock.log 的備註")
args = ap.parse_args()


def say(text):
    print(f"🔊 {text}")
    if shutil.which("say"):
        subprocess.run(["say", "-v", "Meijia", "-r", "200", text],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if args.delay:
    say(f"{args.delay} 秒後重開接收端，請離開浴室並關門")
    end = time.time() + args.delay
    while (left := end - time.time()) > 0:
        if left <= 3.2:
            say(str(int(left + 0.5)))
            time.sleep(max(0, left - int(left)) + 0.6)
        else:
            time.sleep(0.2)

ser = serial.Serial(args.port, args.baud, timeout=0.2)
ser.dtr = False          # IO0 保持高 → 正常開機（不是進燒錄模式）
ser.rts = True           # EN 拉低 = 按住 RST
time.sleep(0.1)
ser.rts = False          # 放開 RST
t_reset = time.time()
print("已重開 B，等待增益鎖定…（這 1～2 秒浴室要沒人、不要碰板子）")

buf, lock = bytearray(), None
while time.time() - t_reset < 10 and lock is None:
    buf += ser.read(4096)
    m = re.search(rb"gain locked: agc_gain (\d+), fft_gain (-?\d+)", buf)
    if m:
        lock = (int(m.group(1)), int(m.group(2)))
if lock is None:
    ser.close()
    raise SystemExit("✗ 10 秒內沒看到 gain locked。檢查：A 有沒有電、B 是不是燒 csi_recv_custom、baud 是否 1500000")
t_lock = time.time() - t_reset

# 鎖定後再收 2 秒，確認資料正常
buf = bytearray()
t0 = time.time()
while time.time() - t0 < 2:
    buf += ser.read(16384)
ser.close()
ids = [int(x) for x in re.findall(rb"\nCSI_DATA,(\d+),", buf)]
# 用 B 的時鐘（local_timestamp，第 19 個欄位）算筆數，避免把序列埠緩衝裡的舊資料也算進來
ts = [int(l.split(b",")[18]) for l in buf.split(b"\n") if l.startswith(b"CSI_DATA") and l.count(b",") > 20]
rate = (len(ts) - 1) / ((ts[-1] - ts[0]) / 1e6) if len(ts) > 2 and ts[-1] > ts[0] else float("nan")
loss = 100 * (1 - len(ids) / (ids[-1] - ids[0] + 1)) if len(ids) > 1 else float("nan")
agcs = set(re.findall(rb",(\d+),(-?\d+),256,\d+,\"\[", buf))

print(f"✓ 增益已鎖定：agc_gain {lock[0]}, fft_gain {lock[1]}（重開後 {t_lock:.1f} 秒）")
print(f"  鎖定後 2 秒：{rate:.0f} 筆/秒，遺失 {loss:.1f}%，行內增益值 {sorted(set((int(a), int(f)) for a, f in agcs))}")
if rate < 50:
    print("  ⚠ 筆數偏低：檢查 A 的行動電源")

day = datetime.now().strftime("%Y%m%d")
os.makedirs(os.path.join("data", "raw", day), exist_ok=True)
log = os.path.join("data", "raw", day, "gain_lock.log")
with open(log, "a", encoding="utf-8") as f:
    f.write(f"{datetime.now().isoformat(timespec='seconds')}\tagc_gain={lock[0]}\tfft_gain={lock[1]}"
            f"\trate={rate:.0f}\tloss={loss:.1f}%\tnote={args.note}\n")
print(f"  已記錄到 {log}")
