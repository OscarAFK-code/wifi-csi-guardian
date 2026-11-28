"""
bath_session.py — 浴室可行性測試：照清單一項一項錄，Mac 會用語音提示
用法：
  python tools/bath_session.py -p /dev/cu.usbserial-A5069RR4
  python tools/bath_session.py -p ... --only b07,b08      # 只錄某幾項（重錄用）
  python tools/bath_session.py -p ... --prep 20           # 一個人錄：給 20 秒走進浴室就定位

流程（每一項）：
  1. 螢幕顯示情境說明 → 按 Enter 開始
  2. 準備時間（預設 8 秒）：受試者就定位，語音倒數「3、2、1、開始」
  3. 錄製 40 秒：語音在中途提示動作（例如第 7 項會提示「坐下」「躺下」）
  4. 語音「結束」→ 存檔 → 下一項
存檔：data/raw/<日期>/<檔名>.csv，格式與 csi_logger.py 相同。
"""
import argparse
import os
import shutil
import subprocess
import time
from datetime import datetime

import serial
from csi_common import CSIParser

# (檔名, 秒數, 是否有人, 說明, 中途語音提示 [(秒, 文字), ...])
SCENARIOS = [
    ("b01_empty", 40, False, "沒人。所有人離開浴室、門關上，門外的人也不要走動", []),
    ("b02_walk_dry", 40, True, "在馬桶和洗手台這一側來回走動、轉身，持續不停", []),
    ("b03_walk_shower", 40, True, "在淋浴區來回走動、轉身（不開水）", []),
    ("b04_stand_still", 40, True, "站在馬桶前，盡量不動（正常呼吸）", []),
    ("b05_toilet_sit", 40, True, "穿著衣服坐在馬桶上滑手機", []),
    ("b06_sit_stand", 40, True, "跟著語音：坐下、站起來，重複",
     [(3, "坐下"), (9, "站起來"), (15, "坐下"), (21, "站起來"), (27, "坐下"), (33, "站起來")]),
    ("b07_to_floor", 40, True, "地板要乾、鋪浴墊。跟著語音慢慢坐到地上、躺下、不動、起來（做兩輪）",
     [(2, "慢慢坐到地上"), (6, "躺下"), (9, "不要動"), (16, "起來"), (21, "慢慢坐到地上"),
      (25, "躺下"), (28, "不要動"), (35, "起來")]),
    ("b08_lie_still", 40, True, "躺在浴墊上，完全不動（正常呼吸）", []),
    ("b09_empty_again", 40, False, "沒人。所有人離開浴室、門關上", []),
    ("b10_walk_dry_r2", 40, True, "再一次：在馬桶和洗手台這一側來回走動", []),
]

HAS_SAY = shutil.which("say") is not None


def say(text, wait=False):
    """用 Mac 內建語音唸出來（台灣中文語音 Meijia）。非 Mac 就只印在螢幕上。"""
    print(f"   🔊 {text}")
    if HAS_SAY:
        p = subprocess.Popen(["say", "-v", "Meijia", "-r", "200", text],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if wait:
            p.wait()


def record(ser, path, name, seconds, prep, cues, note):
    parser = CSIParser()
    # 準備時間：持續讀序列埠（丟掉資料，但保留表頭與增益資訊）
    say(f"準備，{prep} 秒後開始" if prep > 5 else "準備")
    t0 = time.time()
    spoken = set()
    while time.time() - t0 < prep:
        left = prep - (time.time() - t0)
        for n in (3, 2, 1):
            if left <= n and n not in spoken:
                spoken.add(n)
                say(str(n))
        parser.feed(ser.readline().decode(errors="ignore"))
    say("開始")

    rows, n_ok = [], 0
    rebooted = False
    t_start = time.time()
    cue_i = 0
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# name={name} note={note} start={datetime.now().isoformat()}\n")
        f.write("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n")
        last_print = t_start
        while (el := time.time() - t_start) < seconds:
            if cue_i < len(cues) and el >= cues[cue_i][0]:
                print()
                say(cues[cue_i][1])
                cue_i += 1
            try:
                line = ser.readline().decode(errors="ignore")
            except serial.SerialException:
                print("\n⚠ 序列埠中斷，已存下目前資料")
                break
            if not rebooted and ("gain locked" in line or "ESP-ROM" in line):
                rebooted = True  # B 重開 → 增益重新校正了，這一項的資料前後不一致
                print("\n   ⚠ B 重新開機了（增益重新校正）！這一項要重錄，先跑 tools/b_reset.py")
                say("接收端重新開機了，這一項要重錄")
            info = parser.feed(line)
            if info:
                rows.append(f"{time.time():.4f},{info['local_timestamp']},{info['id']},{info['rssi']},"
                            f"{info['agc_gain']},{info['fft_gain']},{info['comp_gain']},"
                            f"{' '.join(map(str, info['raw']))}\n")
                n_ok += 1
            if len(rows) >= 200:
                f.writelines(rows)
                rows.clear()
            if time.time() - last_print >= 1:
                print(f"\r   錄製中 {el:4.0f}/{seconds} 秒  {n_ok / max(el, 1e-6):5.1f} 筆/秒",
                      end="", flush=True)
                last_print = time.time()
        f.writelines(rows)
    say("結束", wait=False)
    el = time.time() - t_start
    rate = n_ok / max(el, 1e-6)
    print(f"\n   ✓ {path}  共 {n_ok} 筆，{rate:.1f} 筆/秒")
    if rebooted:
        print("   ⚠ 這一項錄製中 B 重開過，請用 --only 重錄")
    if rate < 50:
        print("   ⚠ 筆數偏低：檢查發射端的行動電源是否斷電")
    return rate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--port", required=True)
    ap.add_argument("-b", "--baud", type=int, default=1500000)
    ap.add_argument("--prep", type=int, default=8, help="每項開始前的準備秒數（一個人錄建議 20）")
    ap.add_argument("--only", default="", help="只錄這些項目，例如 b07,b08")
    ap.add_argument("--note", default="", help="寫進每個檔案的備註（擺位等）")
    ap.add_argument("--seconds", type=int, default=0, help="覆寫每項錄製秒數（試跑用）")
    ap.add_argument("--day", default="", help="存到 data/raw/<day>/（跨午夜補錄時用，讓同一個 session 放在同一個資料夾）")
    args = ap.parse_args()

    items = SCENARIOS
    if args.only:
        keys = [k.strip() for k in args.only.split(",")]
        items = [s for s in SCENARIOS if s[0].split("_")[0] in keys or s[0] in keys]

    day = args.day or datetime.now().strftime("%Y%m%d")
    out_dir = os.path.join("data", "raw", day)
    os.makedirs(out_dir, exist_ok=True)
    if not HAS_SAY:
        print("（找不到 say 指令，語音提示只會顯示在螢幕上）")

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    print(f"共 {len(items)} 項，存到 {out_dir}/\n")
    try:
        for i, (name, secs, person, desc, cues) in enumerate(items, 1):
            path = os.path.join(out_dir, f"{name}.csv")
            if os.path.exists(path):
                path = os.path.join(out_dir, f"{name}_{datetime.now():%H%M%S}.csv")
            print("=" * 60)
            print(f"[{i}/{len(items)}] {name}（{secs} 秒）{'👤 有人' if person else '🚫 沒人'}")
            print(f"   {desc}")
            if cues:
                print("   語音提示：" + "、".join(f"{t}s {c}" for t, c in cues))
            ans = input("   準備好按 Enter 開始（s = 跳過，q = 結束）：").strip().lower()
            if ans == "q":
                break
            if ans == "s":
                continue
            ser.reset_input_buffer()
            secs = args.seconds or secs
            record(ser, path, name, secs, args.prep, [c for c in cues if c[0] < secs], args.note)
    except KeyboardInterrupt:
        print("\n已中止")
    finally:
        ser.close()
    print("\n全部完成。分析：python tools/analyze.py \"data/raw/%s/b*.csv\"" % day)


if __name__ == "__main__":
    main()
