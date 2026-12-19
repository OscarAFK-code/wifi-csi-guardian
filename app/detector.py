"""
detector.py — 儀表板用按鈕啟動／停止即時偵測（ml/realtime.py），並讀它寫的即時畫面（data/live_frame.json）

為什麼偵測還是另一個程式（不是塞進儀表板）：跌倒警報是最重要的功能。儀表板會叫 AI 寫摘要（可能卡好幾秒）、
網頁也可能出錯；分開跑，儀表板出事時偵測和推播照樣運作。所以：
  - 偵測用自己的行程組（start_new_session）：在終端機按 Ctrl+C 關儀表板，不會同時把偵測打斷在一半；
    儀表板正常結束時才把它好好停掉（送 SIGINT，讓它把事件紀錄收尾）
  - 儀表板當掉、偵測還在跑：pid 記在 data/detect.pid，重開儀表板會接手（可以停止、看狀態）
  - 外面已經有偵測在跑（例如 tools/demo_launcher.py 開的）：不重複啟動，避免兩個程式搶同一個 USB 埠
只接受固定幾種模式；重播檔只能從 data/replay/（進 git 的展示用資料）或 data/raw/ 底下挑（網頁不能叫它跑任意指令或讀任意檔案）
"""
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REALTIME = os.path.join(ROOT, "ml", "realtime.py")
LIVE_PATH = os.path.join(ROOT, "data", "live_frame.json")
PID_PATH = os.path.join(ROOT, "data", "detect.pid")
RAW_DIR = os.path.join(ROOT, "data", "raw")
DEMO_DIR = os.path.join(ROOT, "data", "replay")   # 進 git 的展示用重播檔（任何一台 Mac clone 下來就有）
DEMO_PREFIX = "replay/"                            # 清單裡 data/replay/ 的檔案用這個開頭，和 data/raw/ 的區分
LOG_DIR = os.path.join(ROOT, "data", "demo_logs")
MODEL = os.path.join(ROOT, "models", "rf_S01+S02_to_S03+S03b.joblib")
DEFAULT_REPLAY = DEMO_PREFIX + "demo_20261216_2148.csv.gz"     # 決賽影片那次的浴室實機紀錄
# 重播檔的建議開始秒數與說明（網頁的下拉選單照這份顯示）
REPLAY_NOTES = {
    DEMO_PREFIX + "demo_20261216_2148.csv.gz": {"from_sec": 0, "note": "決賽影片那次（12/16 浴室實機）：校正 60 秒，約第 104 秒倒下、第 112 秒警報"},
    DEMO_PREFIX + "demo_20261201_2123.csv.gz": {"from_sec": 0, "note": "初賽影片那次（12/01 浴室實機）：校正 60 秒，約第 117 秒倒下、第 125 秒警報"},
    os.path.join("nb", "S03b_20261201", "csi.csv"): {"from_sec": 28, "note": "期末考 S03b（語音帶動作）：約第 134 秒警報"},
}
TABLE_MODEL = os.path.join(ROOT, "models", "demo_table.joblib")   # 決賽桌子展示（ml/train_demo.py）
FRESH_SEC = 3.0          # 即時畫面超過這麼久沒更新 = 偵測沒在跑

MODES = {
    "table": "實機：桌子展示（現場校正＋桌子擺位模型）",
    "bathroom": "實機：浴室模式（凍結模型）",
    "booth": "實機：展場模式（現場校正＋規則）",
    "replay": "重播錄好的資料",
}


def _is_csi(path):
    """CSI 訊號檔：前幾行（# 開頭的註解之後）是 t_host,… 的欄位列"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _ in range(5):
                line = f.readline()
                if not line.startswith("#"):
                    return line.startswith("t_host,")
    except OSError:
        pass
    return False


def _alive(pid):
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    except OSError:
        return False
    try:
        # -ww：不截斷（Linux 的 ps 不在終端機時只印 80 欄，長路徑會看不到 realtime.py；CI 抓到的）
        cmd = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=2).stdout
    except Exception:  # noqa: BLE001
        return True
    return "realtime.py" in cmd               # pid 被別的程式重複使用：不算


class Detector:
    def __init__(self, live_path=LIVE_PATH, python=sys.executable, script=REALTIME, raw_dir=RAW_DIR,
                 model=MODEL, log_dir=LOG_DIR, pid_path=PID_PATH, demo_dir=DEMO_DIR):
        self.live_path, self.python, self.script = live_path, python, script
        self.raw_dir, self.model, self.log_dir, self.pid_path = raw_dir, model, log_dir, pid_path
        self.demo_dir = demo_dir
        self.proc, self.pid, self.opts, self.started, self.log_path, self.exit = None, None, None, None, None, None
        self.lock = threading.RLock()            # stop() 裡面會呼叫 status()：同一個執行緒要能再拿一次
        self._adopt()

    # ---------------- 狀態 ----------------
    def _adopt(self):
        """儀表板重開：上一次啟動的偵測還在跑 → 接手"""
        try:
            with open(self.pid_path, encoding="utf-8") as f:
                pid, started, log = f.read().strip().split("\t")[:3]
            if _alive(int(pid)):
                self.pid, self.started, self.log_path = int(pid), float(started), log or None
                self.opts = {"mode": "adopted", "label": "上次啟動的偵測（儀表板重開後接手）"}
                return
        except (OSError, ValueError):
            pass
        self._clear_pid()

    def _clear_pid(self):
        try:
            os.remove(self.pid_path)
        except OSError:
            pass

    def running(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                return True
            self.exit = self.proc.returncode
            self.proc, self.pid = None, None
            self._clear_pid()
            return False
        if self.pid is not None and not _alive(self.pid):
            self.pid = None
            self._clear_pid()
        return self.pid is not None

    def frame_age(self):
        try:
            return time.time() - os.path.getmtime(self.live_path)
        except OSError:
            return None

    def replay_files(self):
        """展示用 data/replay/ 在前（決賽影片那次最前面），再來是 data/raw/ 底下的 csv（最新的在前）"""
        demo = []
        if os.path.isdir(self.demo_dir):
            demo = sorted((DEMO_PREFIX + f for f in os.listdir(self.demo_dir) if f.endswith((".csv", ".csv.gz"))),
                          key=lambda r: (r != DEFAULT_REPLAY, r not in REPLAY_NOTES, r))
        out = []
        if os.path.isdir(self.raw_dir):
            for d, _, fs in os.walk(self.raw_dir):
                for f in fs:
                    full = os.path.join(d, f)
                    if f.endswith(".csv") and _is_csi(full):   # 標籤檔（labels.csv）等不是訊號，不能重播
                        out.append((os.path.getmtime(full), os.path.relpath(full, self.raw_dir)))
        raw = [r for _, r in sorted(out, reverse=True)][:60]
        known = [r for r in raw if r in REPLAY_NOTES]          # 期末考 S03b 這類有說明的放前面
        return demo + known + [r for r in raw if r not in REPLAY_NOTES]

    def replay_path(self, rel):
        if rel.startswith(DEMO_PREFIX):
            return os.path.join(self.demo_dir, rel[len(DEMO_PREFIX):])
        return os.path.join(self.raw_dir, rel)

    def _tail(self, n=14):
        if not self.log_path or not os.path.exists(self.log_path):
            return []
        with open(self.log_path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 6000))
            lines = f.read().decode("utf-8", "replace").splitlines()
        return [ln for ln in lines if ln.strip() and not set(ln.strip()) <= {"!"}][-n:]

    def status(self, q=None):
        with self.lock:
            run = self.running()
            age = self.frame_age()
            ours = run
            return {
                "running": run,
                "external": (not ours) and age is not None and age < FRESH_SEC,   # 別的地方開的（例如 demo_launcher）
                "opts": self.opts if run else None,
                "started": self.started if run else None,
                "exit": None if run else self.exit,
                "log": self._tail(),
                "modes": MODES,
                "has_model": os.path.exists(self.model),
                "has_table_model": os.path.exists(TABLE_MODEL),
                "files": self.replay_files(),
                "file_notes": REPLAY_NOTES,
            }

    # ---------------- 啟動／停止 ----------------
    def command(self, body):
        """把網頁送來的選項換成固定的指令；不認得的一律拒絕"""
        mode = body.get("mode")
        if mode not in MODES:
            raise ValueError("模式不正確")
        cmd = [self.python, "-u", self.script, "--no-gui", "--live-json", self.live_path]
        opts = {"mode": mode, "label": MODES[mode]}
        calib = float(body.get("calib_sec") or (25 if mode in ("booth", "table") else 60))
        if not 10 <= calib <= 120:
            raise ValueError("校正秒數要在 10～120 秒")
        if mode == "replay":
            rel = str(body.get("file") or "")
            if rel not in self.replay_files():
                raise ValueError("重播檔要從清單裡選（data/replay/ 或 data/raw/）")
            start = float(body.get("from_sec") or 0)
            speed = float(body.get("speed") or 1)
            if not 0 <= start <= 36000 or not 0.25 <= speed <= 8:
                raise ValueError("開始秒數或倍速不正確")
            rule = bool(body.get("booth_rule")) or not os.path.exists(self.model)
            cmd += ["--simulate", self.replay_path(rel), "--from-sec", f"{start:g}", "--speed", f"{speed:g}"]
            if rule:
                cmd += ["--mode", "booth"]
            opts.update(file=rel, from_sec=start, speed=speed, rule="booth" if rule else "model",
                        label=f"重播 {rel}（第 {start:g} 秒起，{speed:g} 倍速，{'展場規則' if rule else '凍結模型'}）")
        elif mode == "booth":
            cmd += ["--mode", "booth"]
        elif mode == "table":
            if not os.path.exists(TABLE_MODEL):
                raise ValueError("還沒有桌子擺位模型（models/demo_table.joblib），先錄資料、跑 ml/train_demo.py")
            cmd += ["--mode", "table", "--model", TABLE_MODEL]
        elif not os.path.exists(self.model):
            raise ValueError("這台電腦沒有浴室模型（models/*.joblib），請用展場模式或重播")
        cmd += ["--calib-sec", f"{calib:g}"]
        opts["calib_sec"] = calib
        if body.get("no_voice"):
            cmd.append("--no-voice")
        return cmd, opts

    def start(self, body):
        with self.lock:
            if self.running():
                raise ValueError("偵測已經在執行，先按「停止」")
            age = self.frame_age()
            if age is not None and age < FRESH_SEC:
                raise ValueError("另一個偵測程式正在執行（例如 demo_launcher 開的視窗），先關掉那個，避免兩個程式搶同一個板子")
            cmd, opts = self.command(body)
            os.makedirs(self.log_dir, exist_ok=True)
            self.log_path = os.path.join(self.log_dir, f"detect_{datetime.now():%Y%m%d_%H%M%S}.log")
            log = open(self.log_path, "w", encoding="utf-8")
            env = {**os.environ, "PYTHONUNBUFFERED": "1"}
            self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         cwd=ROOT, env=env, start_new_session=True)
            log.close()
            self.pid, self.opts, self.started, self.exit = self.proc.pid, opts, time.time(), None
            with open(self.pid_path, "w", encoding="utf-8") as f:
                f.write(f"{self.pid}\t{self.started}\t{self.log_path}")
        return self.status()

    def stop(self, body=None, wait=6.0):
        """先送 SIGINT（等同 Ctrl+C：realtime.py 會把事件紀錄收尾），等不到再 SIGTERM、SIGKILL"""
        with self.lock:
            if not self.running():
                return self._stopped()
            pid = self.pid
            for sig, t in ((signal.SIGINT, wait), (signal.SIGTERM, 2.0), (signal.SIGKILL, 1.0)):
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    break
                end = time.time() + t
                while time.time() < end:
                    if self.proc is not None and self.proc.poll() is not None:
                        break
                    if self.proc is None and not _alive(pid):
                        break
                    time.sleep(0.1)
                if not self.running():
                    break
            self.running()
            self.proc, self.pid = None, None
            self._clear_pid()
        return self._stopped()

    def _stopped(self):
        try:                                       # 畫面檔留著會讓網頁以為還在跑（3 秒內）：直接刪
            os.remove(self.live_path)
        except OSError:
            pass
        return self.status()

    def live(self, q=None):
        """即時畫面；超過 FRESH_SEC 秒沒更新就當作沒在跑"""
        age = self.frame_age()
        if age is None or age > FRESH_SEC:
            return {"fresh": False}
        import json
        try:
            with open(self.live_path, encoding="utf-8") as f:
                fr = json.load(f)
        except (OSError, ValueError):
            return {"fresh": False}
        fr["fresh"], fr["age_s"] = True, round(age, 2)
        return fr
