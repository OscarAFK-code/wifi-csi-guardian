"""
demo_launcher.py — 決賽攤位一個指令開啟所有展示視窗（W1）
  1. 現場實機：python ml/realtime.py --mode booth --calib-sec 25   （要接 B；校正時請大家退開）
  2. 浴室真實資料重播：python ml/realtime.py --simulate <S03b> --from-sec 28   （凍結模型，主要成績）
  3. 家屬儀表板：streamlit run app/dashboard.py   （有這個檔案才開）
用法（在專案根目錄、source activate.sh 之後）：
  python tools/demo_launcher.py                     # 全開
  python tools/demo_launcher.py --no-live           # 板子出問題：只開重播＋儀表板（備援第 2 步）
  python tools/demo_launcher.py --dry-run           # 只印出指令，不執行
Ctrl+C 一次關掉全部。每個視窗自己的輸出存在 data/demo_logs/（不進 git）。
重播檔預設是期末考 S03b（從第 28 秒、沒人的時候開始；第 134 秒附近會出現跌倒警報，見 progress.md 12/01）。
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPLAY = os.path.join(ROOT, "data", "raw", "nb", "S03b_20261201", "csi.csv")


def main():
    ap = argparse.ArgumentParser(description="決賽展示：一次開啟即時、重播、儀表板")
    ap.add_argument("--no-live", action="store_true", help="不開現場實機（沒有板子或板子不穩）")
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--no-dashboard", action="store_true")
    ap.add_argument("--replay-file", default=REPLAY)
    ap.add_argument("--replay-from", type=float, default=28.0)
    ap.add_argument("--replay-speed", type=float, default=1.0)
    ap.add_argument("--calib-sec", type=float, default=25.0, help="展場模式校正秒數")
    ap.add_argument("--port", default=None, help="B 的序列埠（預設自動找 usbserial）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    py = sys.executable
    jobs = []
    if not args.no_live:
        cmd = [py, "ml/realtime.py", "--mode", "booth", "--calib-sec", str(args.calib_sec)]
        if args.port:
            cmd += ["--port", args.port]
        else:
            import glob
            ports = sorted(glob.glob("/dev/cu.usbserial-*"))
            if not ports:
                print("⚠ 找不到 usbserial（B 沒接？）→ 跳過現場實機；先跑 python tools/preflight.py 看建議")
            else:
                cmd += ["--port", ports[0]]
                jobs.append(("live", cmd))
    if not args.no_replay:
        if os.path.exists(args.replay_file):
            jobs.append(("replay", [py, "ml/realtime.py", "--simulate", args.replay_file, "--from-sec",
                                    str(args.replay_from), "--speed", str(args.replay_speed), "--no-voice"]))
        else:
            print(f"⚠ 找不到重播檔 {os.path.relpath(args.replay_file, ROOT)} → 跳過重播（這台電腦沒有 data/raw？）")
    dash = os.path.join(ROOT, "app", "dashboard.py")
    if not args.no_dashboard:
        if os.path.exists(dash) and shutil.which("streamlit"):
            jobs.append(("dashboard", ["streamlit", "run", dash, "--server.headless", "false"]))
        else:
            print("⚠ 沒有 app/dashboard.py 或沒有安裝 streamlit → 跳過儀表板")
    if not jobs:
        print("沒有可以開的視窗。")
        return 2
    log_dir = os.path.join(ROOT, "data", "demo_logs")
    os.makedirs(log_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    procs = []
    for name, cmd in jobs:
        print(f"▶ {name}: {' '.join(os.path.relpath(c, ROOT) if c.startswith(ROOT) else c for c in cmd)}")
        if args.dry_run:
            continue
        log = open(os.path.join(log_dir, f"{stamp}_{name}.log"), "w", encoding="utf-8")
        procs.append((name, subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT), log))
        time.sleep(1.0)              # 視窗依序出現，不要疊在一起
    if args.dry_run:
        return 0
    print("\n全部啟動。Ctrl+C 關掉全部；記錄在 data/demo_logs/")
    try:
        while True:
            for name, p, _ in procs:
                if p.poll() is not None:
                    print(f"⚠ {name} 結束了（代碼 {p.returncode}），看 data/demo_logs/{stamp}_{name}.log")
                    procs = [x for x in procs if x[1] is not p]
            if not procs:
                return 1
            time.sleep(2)
    except KeyboardInterrupt:
        for _, p, log in procs:
            p.send_signal(signal.SIGINT)
        time.sleep(1.0)
        for _, p, log in procs:
            if p.poll() is None:
                p.terminate()
            log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
