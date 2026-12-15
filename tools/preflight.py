"""
preflight.py — 開機前一鍵檢查（決賽 W1）：插上 B → 跑這支 → 全綠才開始展示
比喻：飛機起飛前的檢查表，一項一項打勾，有紅燈就照建議處理。

用法：
  python tools/preflight.py                         # 自動找 /dev/cu.usbserial-*，錄 10 秒
  python tools/preflight.py -p /dev/cu.usbserial-A5069RR4 -t 15
  python tools/preflight.py --load data/raw/20261219/realtime_093000.csv   # 用錄好的 csv 檢查（不用板子）
檢查（依序，前一項紅燈就停）：
  1. 序列埠：有沒有 usbserial（UART 孔）；只看到 usbmodem = 插錯孔
  2. 收資料：10 秒內有沒有 CSI_DATA；有沒有等到 gain locked（B 剛開機）
  3. 封包率 ≥ 80 筆/秒、遺失率 ≤ 10%、亂碼行數、增益是否固定
  4. 沒人時的雜訊：每封包正規化後的動作指數（%）；人要離板子 2 公尺以上
門檻和 W2 品質閘門（config/quality_gate.yaml）一致：閘門的 DEGRADED 線就是這裡的黃燈。
建議訊息寫給現場的人看，不用懂程式也能照做。
"""
import argparse
import glob
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "ml"))
from csi_common import CSIParser  # noqa: E402

GREEN, YELLOW, RED = "🟢", "🟡", "🔴"
RATE_OK, RATE_MIN = 80.0, 50.0          # 和 quality_gate.yaml 的 degraded / unavailable 一樣
LOSS_OK, LOSS_MAX = 0.10, 0.25
# 沒人的動作指數（每封包正規化、0.5 秒視窗，單位 %）。暫定值（合成資料 1.6%）；
# 要用開發機錄的「浴室沒人」與展場預演實測更新，記在 results/finals/booth_rehearsal.md
NOISE_OK, NOISE_MAX = 4.0, 8.0

TIPS = {
    "no_port": "找不到 usbserial：(1) 確認 B 插的是 UART 孔（另一個孔是 usbmodem，不要用）(2) 換一條 USB 線（有些只能充電）(3) 重插後等 3 秒",
    "wrong_port": "只看到 usbmodem：B 插到晶片原生 USB 孔了，請改插 UART 孔",
    "no_data": "10 秒沒有 CSI_DATA：(1) A 有沒有電（行動電源可能自動斷電，按一下或換插座）(2) B 可能被燒成別的程式：跑 esptool.py read_mac 確認，再照 CLAUDE.md verify_flash (3) A、B 頻道要一樣",
    "low_rate": "封包率太低：(1) 兩片板子靠近一點（2～3 公尺內、中間沒有人和金屬）(2) 天線朝上、正面相對 (3) 會場 WiFi 太擠 → 換頻道韌體（docs/finals/channel_sop.md）",
    "high_loss": "遺失太多：(1) 兩片之間不要站人 (2) 換頻道（1、6、11 依序試）(3) 確認是 1500000 baud 的 csi_recv_custom",
    "garbage": "亂碼行偏多：USB 線接觸不良或太長 → 換線、不要用 USB 集線器",
    "gain": "增益在跳：B 中途重開過（線被碰到？）→ 人離開、不碰板子，跑 python tools/b_reset.py 重新鎖增益",
    "noise": "沒人時雜訊偏大：(1) 人離板子 2 公尺以上 (2) 板子要固定、不要晃 (3) 旁邊一直有人走動 → 校正時請大家退開 20 秒",
}


def find_port():
    us = sorted(glob.glob("/dev/cu.usbserial-*"))
    if us:
        return us[0], None
    if glob.glob("/dev/cu.usbmodem*"):
        return None, "wrong_port"
    return None, "no_port"


def read_serial(port, baud, seconds):
    import serial
    ser = serial.Serial(port, baud, timeout=0.2)        # 不碰 DTR/RTS → 不會重開 B
    parser, rows, n_lines, n_bad, gain_locked = CSIParser(), [], 0, 0, False
    t_end = time.time() + seconds
    while time.time() < t_end:
        line = ser.readline().decode(errors="ignore")
        if not line:
            continue
        n_lines += 1
        if "gain locked" in line:
            gain_locked = True
        try:
            info = parser.feed(line)
        except Exception:  # noqa: BLE001
            n_bad += 1
            continue
        if line.startswith("CSI_DATA") and (not info or info.get("raw") is None or len(info["raw"]) != 256):
            n_bad += 1
            continue
        if info and info.get("id") is not None:
            rows.append((time.time(), info["id"], info.get("agc_gain"), info.get("fft_gain"), np.asarray(info["raw"])))
    ser.close()
    return rows, n_lines, n_bad, gain_locked


def read_csv(path, seconds):
    from prep import load_csv
    d = load_csv(path)
    k = d["th"] < d["th"][0] + seconds
    rows = [(d["th"][i], d["ids"][i], d["agc"][i], d["fft"][i], d["raw"][i]) for i in np.flatnonzero(k)]
    return rows, len(rows) + d["n_bad"], d["n_bad"], False


def motion_pct(raw):
    """每封包正規化（prep.amp_norm，平均 = 100）→ 0.5 秒視窗的標準差平均 = 動作指數（%）；取中位數"""
    from prep import amp_norm
    x = amp_norm(np.asarray(raw, np.int16))
    w = 45                                               # 約 0.5 秒（90 筆/秒）
    if len(x) < 2 * w:
        return float("nan")
    v = [x[i:i + w].std(axis=0).mean() for i in range(0, len(x) - w, w // 2)]
    return float(np.median(v))


def report(rows, n_lines, n_bad, gain_locked, seconds):
    res = []
    if not rows:
        res.append((RED, "收資料", "沒有收到 CSI_DATA", TIPS["no_data"]))
        return res
    t = np.array([r[0] for r in rows])
    ids = np.array([r[1] for r in rows], np.int64)
    dur = max(t[-1] - t[0], 1e-6)
    rate = (len(rows) - 1) / dur
    d = np.diff(ids)
    d = d[d > 0]
    loss = 1 - len(d) / d.sum() if len(d) else 0.0
    gains = {(int(r[2]), int(r[3])) for r in rows if r[2] is not None and r[3] is not None}
    res.append((GREEN, "收資料", f"{len(rows)} 筆／{dur:.1f} 秒" + ("（剛開機、已鎖增益）" if gain_locked else ""), ""))
    res.append((GREEN if rate >= RATE_OK else YELLOW if rate >= RATE_MIN else RED, "封包率",
                f"{rate:.1f} 筆/秒（正常 86～91；≥ {RATE_OK:.0f} 綠）", "" if rate >= RATE_OK else TIPS["low_rate"]))
    res.append((GREEN if loss <= LOSS_OK else YELLOW if loss <= LOSS_MAX else RED, "遺失率",
                f"{loss:.1%}（正常 1～6%；≤ {LOSS_OK:.0%} 綠）", "" if loss <= LOSS_OK else TIPS["high_loss"]))
    bad_frac = n_bad / max(n_lines, 1)
    res.append((GREEN if bad_frac < 0.01 else YELLOW if bad_frac < 0.05 else RED, "亂碼",
                f"{n_bad} 行（{bad_frac:.1%}）", "" if bad_frac < 0.01 else TIPS["garbage"]))
    res.append((GREEN if len(gains) == 1 else RED, "增益", f"{sorted(gains)}", "" if len(gains) == 1 else TIPS["gain"]))
    mp = motion_pct([r[4] for r in rows])
    res.append((GREEN if mp <= NOISE_OK else YELLOW if mp <= NOISE_MAX else RED, "沒人雜訊",
                f"{mp:.1f}%（≤ {NOISE_OK:.0f}% 綠；門檻待展場預演確認）", "" if mp <= NOISE_OK else TIPS["noise"]))
    return res


def main():
    ap = argparse.ArgumentParser(description="開機前一鍵檢查")
    ap.add_argument("-p", "--port", default=None)
    ap.add_argument("-b", "--baud", type=int, default=1500000)
    ap.add_argument("-t", "--seconds", type=float, default=10.0)
    ap.add_argument("--load", help="用錄好的 csv 檢查（不用板子）")
    args = ap.parse_args()
    t0 = time.time()
    print("== 開機前檢查（preflight）==  請大家離板子 2 公尺以上、不要碰板子和線\n")
    if args.load:
        print(f"{GREEN} 序列埠：（用檔案 {args.load}）")
        data = read_csv(args.load, args.seconds)
    else:
        port, err = (args.port, None) if args.port else find_port()
        if err or (port and not os.path.exists(port)):
            print(f"{RED} 序列埠：找不到\n   → {TIPS[err or 'no_port']}")
            sys.exit(2)
        print(f"{GREEN} 序列埠：{port}（{args.baud} baud）\n   收 {args.seconds:.0f} 秒資料中…", flush=True)
        try:
            data = read_serial(port, args.baud, args.seconds)
        except Exception as e:  # noqa: BLE001
            print(f"{RED} 序列埠打不開：{e}\n   → 是不是另一個程式（realtime.py、csi_live.py）正在用？先關掉它")
            sys.exit(2)
    res = report(*data, args.seconds)
    for light, name, val, tip in res:
        print(f"{light} {name}：{val}")
        if tip:
            print(f"   → {tip}")
    worst = RED if any(r[0] == RED for r in res) else YELLOW if any(r[0] == YELLOW for r in res) else GREEN
    msg = {GREEN: "全部綠燈：可以開始（python tools/demo_launcher.py）",
           YELLOW: "有黃燈：可以展示，但先照建議處理一下再跑一次",
           RED: "有紅燈：先照建議處理，處理不了就改用重播模式（docs/finals/checklist.md 備援順序）"}[worst]
    print(f"\n{worst} 結論：{msg}（用時 {time.time() - t0:.0f} 秒）")
    sys.exit(0 if worst == GREEN else 1 if worst == YELLOW else 2)


if __name__ == "__main__":
    main()
