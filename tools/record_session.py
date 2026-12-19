"""
record_session.py — 正式收訓練資料：Mac 用語音帶受試者做動作，語音的時間表就是標籤
用法（在浴室門外的 Mac 上，你自己的終端機跑，因為要按 Enter）：
  python tools/record_session.py --bath school --session S01 --subjects P1,P2,P3
  python tools/record_session.py ... --blocks fall_dry,fall_shower --subjects P2   # 補錄某幾個區塊
  python tools/record_session.py --bath nb --session S04a --subjects P1,P3 --daily-use 2 --prep 20   # 決賽 W3 日常使用（每人 2 輪，約 45 分鐘）
  python tools/record_session.py ... --speed 0.2          # 試跑：所有時間縮成 20%（存到 _test 資料夾，不能拿來訓練）
  python tools/record_session.py --no-serial --speed 0.1  # 不接板子，只試語音和流程
  python tools/record_session.py --layout table --bath table --session T01 --subjects P1,P2   # 決賽展示：桌子擺位（約 30 分鐘）
流程：
  開頭沒人（先自動重開 B 校正增益，再錄 60 秒）
  → 每個受試者：日常 → 困難負樣本 → 跌倒（乾區）→ 跌倒（淋浴區）
  → 結尾沒人 60 秒
  每個區塊開始前按 Enter；區塊裡面自動跟著語音做。區塊結束可以輸入 x，把這個區塊標成作廢。
  CSI 整個 session 連續錄（背景執行緒），區塊之間的空檔也有錄，只是沒有標籤，訓練時會跳過。
標籤（5 類）：empty 沒人 / active 有人在動 / still 有人靜止 / fall 跌倒 / lying 躺在地上不動
  transition = 換位置的空檔，訓練時跳過。detail 欄位記細項（例如 fall_front_dry、bend_pick），之後可以重新合併。
輸出 data/raw/<bath>/<session>_<日期>/：
  csi.csv     格式和 bath_session.py 一樣（t_host 是 Mac 的 time.time()）
  labels.csv  t_start,t_end,label,detail,subject,block,rep,cue,bad（時間也是 Mac 的 time.time()）
  meta.json   浴室、受試者、增益鎖定值、韌體版本、每個區塊的封包率與掉包
"""
import argparse
import bisect
import csv
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import Counter, namedtuple
from datetime import datetime

from csi_common import CSIParser

Step = namedtuple("Step", "sec cue label detail")


# ---------------- 動作腳本 ----------------
def empty_steps():
    return [Step(3, "開始錄沒人", "transition", "settle"),
            Step(60, None, "empty", "empty")]


def daily_steps():
    return [
        Step(5, "到乾區，馬桶和洗手台這一側", "transition", "move"),
        Step(60, "在乾區來回走動、轉身", "active", "walk_dry"),
        Step(5, "到淋浴區", "transition", "move"),
        Step(60, "在淋浴區來回走動、轉身", "active", "walk_shower"),
        Step(5, "到洗手台前面", "transition", "move"),
        Step(30, "假裝洗手、洗臉、照鏡子", "active", "sink"),
        Step(5, "坐到馬桶上", "transition", "move"),
        Step(60, "坐著滑手機", "still", "sit_toilet"),
        Step(5, "站起來，站在馬桶前面", "transition", "move"),
        Step(30, "站著不要動", "still", "stand"),
    ]


# (換位置提示, 動作提示, 細項, 動作秒數, 恢復提示, 恢復秒數)
HARD_ACTIONS = [
    ("站到馬桶前面", "快速坐到馬桶上", "sit_fast", 4, "站起來", 4),
    ("站到乾區中間", "彎腰撿地上的東西", "bend_pick", 4, "站好", 3),
    ("站在原地", "蹲下", "squat", 4, "站起來", 4),
    ("站到軟墊旁邊", "慢慢坐到軟墊上", "sit_floor", 6, "起來", 6),
]


def hard_steps(reps=3):
    steps = []
    for move, cue, detail, sec, rec, rec_sec in HARD_ACTIONS:
        steps.append(Step(5, move, "transition", "move"))
        for _ in range(reps):
            steps += [Step(3, "站好", "still", "stand"),
                      Step(sec, cue, "active", detail),
                      Step(rec_sec, rec, "active", "recover")]
    return steps


FALL_DIRS = [("前", "front"), ("側邊", "side"), ("後", "back")]


def fall_steps(zone_cn, zone_en):
    steps = []
    for d_cn, d_en in FALL_DIRS:
        steps += [Step(6, "走到軟墊旁邊站好", "transition", "move"),
                  Step(3, "站好", "still", "stand"),
                  Step(3, f"往{d_cn}倒下", "fall", f"fall_{d_en}_{zone_en}"),
                  Step(10, None, "lying", "lie"),          # 倒下後就躺著不動，不出聲，等「起來」
                  Step(5, "起來", "active", "get_up")]
    return steps


# 決賽 W3：日常使用（補充實驗，不是訓練資料）。照平常的速度做，不刻意做困難動作、不跌倒。
# 每輪約 11 分鐘，最後離開浴室、沒人 90 秒（真實使用也有進出、關門）
DAILY_USE = [
    (10, "進浴室，把門關上", "transition", "enter"),
    (60, "洗手", "daily_use", "wash_hands"),
    (120, "刷牙", "daily_use", "brush_teeth"),
    (180, "上廁所：坐在馬桶上，照平常的樣子", "daily_use", "toilet"),
    (60, "洗臉、整理頭髮", "daily_use", "face"),
    (120, "到淋浴區，假裝洗澡，不要開水", "daily_use", "shower"),
    (45, "整理東西：擦洗手台、放毛巾", "daily_use", "tidy"),
    (8, "離開浴室，把門關上", "transition", "leave"),
    (90, None, "empty", "empty_between"),
]


def daily_use_steps():
    return [Step(sec, cue, label, detail) for sec, cue, label, detail in DAILY_USE]


# ---------------- 決賽展示：桌子擺位（12/18 晚） ----------------
# A 在桌子最左端、B 在最右端，人在桌子前面。展場是開放空間：旁邊一直有人走過、停下來看，
# 所以多錄「兩個人一起走過、站著聊天」，讓模型學會這些不是跌倒。跌倒分桌子左、中、右三個位置。
TABLE_DAILY = [
    (5, "走到桌子前面", "transition", "move"),
    (60, "在桌子前面從左走到右、再走回來，來回走", "active", "walk_past"),
    (45, "站在桌子前面，像在看展示，比手畫腳講話", "active", "talk"),
    (45, "朝桌子走近、再走遠，來回幾次", "active", "approach"),
    (5, "站到桌子中間前面", "transition", "move"),
    (30, "站著不要動", "still", "stand"),
    (5, "坐到椅子上", "transition", "move"),
    (40, "坐著滑手機", "still", "sit_chair"),
]
TABLE_HARD = [
    ("站到椅子前面", "快速坐到椅子上", "sit_fast", 4, "站起來", 4),
    ("站到桌子前面", "彎腰撿地上的東西", "bend_pick", 4, "站好", 3),
    ("站在原地", "蹲下", "squat", 4, "站起來", 4),
    ("站到軟墊旁邊", "慢慢坐到軟墊上", "sit_floor", 6, "起來", 6),
]
TABLE_CROWD = [
    (5, "兩個人都到桌子前面", "transition", "move"),
    (60, "兩個人一起在桌子前面走來走去、交錯走過", "active", "crowd_walk"),
    (45, "兩個人站在桌子前面聊天", "active", "crowd_talk"),
    (30, "一個人站著不動，另一個人從前面走過去、再走回來", "active", "crowd_pass"),
]
TABLE_ZONES = [("桌子左邊", "left"), ("桌子中間", "center"), ("桌子右邊", "right")]


def table_daily_steps():
    return [Step(sec, cue, label, detail) for sec, cue, label, detail in TABLE_DAILY]


def table_hard_steps(reps=3):
    steps = []
    for move, cue, detail, sec, rec, rec_sec in TABLE_HARD:
        steps.append(Step(5, move, "transition", "move"))
        for _ in range(reps):
            steps += [Step(3, "站好", "still", "stand"),
                      Step(sec, cue, "active", detail),
                      Step(rec_sec, rec, "active", "recover")]
    return steps


def table_crowd_steps():
    return [Step(sec, cue, label, detail) for sec, cue, label, detail in TABLE_CROWD]


BLOCK_INFO = {
    "empty_start": "開頭沒人：所有人離開浴室、門關好。按 Enter 會先重開 B 校正增益（約 3 秒），再錄 60 秒",
    "daily": "日常：乾區走 60 秒、淋浴區走 60 秒、洗手台 30 秒、坐馬桶 60 秒、站著不動 30 秒（約 5 分鐘）",
    "hard": "困難負樣本：快速坐下、彎腰撿東西、蹲下、坐到軟墊上，各 3 次（約 3 分鐘）。軟墊先鋪在乾區",
    "fall_dry": "跌倒（乾區）：軟墊鋪在乾區。往前、側邊、往後各倒 1 次，倒下後躺著不動，聽到「起來」再起來（約 1.5 分鐘）\n"
                "   ⚠ 慢慢倒在軟墊上；往後倒要先蹲低、手先撐地，頭不要碰地",
    "fall_shower": "跌倒（淋浴區）：把軟墊移到淋浴區，其他同上（約 1.5 分鐘）",
    "daily_use": "日常使用（決賽 W3）：照語音做洗手、刷牙、上廁所、洗臉、假裝洗澡（不開水）、整理，照平常的速度，"
                 "做完可以自然地等下一個提示；最後離開浴室、關門，沒人 90 秒（約 11 分鐘）\n"
                 "   不要刻意快速坐下、蹲下，也不要跌倒；手機可以帶，但不要放音樂",
    "empty_end": "結尾沒人：所有人離開浴室、門關好，錄 60 秒（用來檢查整場環境有沒有變）",
    # 桌子擺位（--layout table）
    "t_empty_start": "開頭沒人：所有人離桌子 2 公尺以上、不要走動。按 Enter 會先重開 B 校正增益（約 3 秒），再錄 60 秒",
    "t_daily": "日常：桌子前來回走、站著講話、走近走遠、站著不動、坐椅子滑手機（約 4 分鐘）",
    "t_hard": "困難動作：快速坐到椅子上、彎腰撿東西、蹲下、慢慢坐到軟墊上，各 3 次（約 3 分鐘）。軟墊鋪在桌子中間前面",
    "t_crowd": "旁人：兩個人一起在桌子前面走來走去、聊天、從前面走過（約 2.5 分鐘）。這個區塊兩個人都要進去",
    "fall_left": "跌倒（桌子左邊）：把軟墊移到桌子左半邊前面。往前、側邊、往後各倒 1 次，倒下後躺著不動，聽到「起來」再起來（約 1.5 分鐘）\n"
                 "   ⚠ 慢慢倒在軟墊上；往後倒要先蹲低、手先撐地，頭不要碰地。另一個人站遠一點",
    "fall_center": "跌倒（桌子中間）：把軟墊移到桌子中間前面，其他同上（約 1.5 分鐘）",
    "fall_right": "跌倒（桌子右邊）：把軟墊移到桌子右半邊前面，其他同上（約 1.5 分鐘）",
    "t_empty_end": "結尾沒人：所有人離桌子 2 公尺以上，錄 60 秒（用來檢查整場環境有沒有變）",
}
SUBJECT_BLOCKS = ["daily", "hard", "fall_dry", "fall_shower"]


def build_table_plan(subjects, only):
    """桌子擺位：每人 日常 → 困難動作 → 旁人 → 跌倒 左／中／右（每人 9 次跌倒）。
    區塊名稱開頭的 t_ 只是給人看的；empty 開頭結尾的區塊名稱要和浴室一樣（訓練程式用它找「沒人」）"""
    plan = [("empty_start", None, empty_steps())]
    for s in subjects:
        plan += [("t_daily", s, table_daily_steps()), ("t_hard", s, table_hard_steps()),
                 ("t_crowd", s, table_crowd_steps())]
        plan += [(f"fall_{zen}", s, fall_steps(zcn, zen)) for zcn, zen in TABLE_ZONES]
    plan.append(("empty_end", None, empty_steps()))
    if only:
        keep = set(only)
        plan = [b for b in plan if b[0] in keep or ("empty" in keep and b[0].startswith("empty"))]
    return plan


def build_plan(subjects, only, daily_use=0, layout="bathroom"):
    if layout == "table":
        return build_table_plan(subjects, only)
    plan = [("empty_start", None, empty_steps())]
    if daily_use:                       # 每位受試者錄 daily_use 輪；每輪一個區塊（中途中斷只作廢那一輪）
        plan += [("daily_use", s, daily_use_steps()) for s in subjects for _ in range(daily_use)]
        plan.append(("empty_end", None, empty_steps()))
        return plan
    for s in subjects:
        plan += [("daily", s, daily_steps()), ("hard", s, hard_steps()),
                 ("fall_dry", s, fall_steps("乾區", "dry")), ("fall_shower", s, fall_steps("淋浴區", "shower"))]
    plan.append(("empty_end", None, empty_steps()))
    if only:
        keep = set(only)
        plan = [b for b in plan if b[0] in keep or ("empty" in keep and b[0].startswith("empty"))]
    return plan


# ---------------- 語音 ----------------
class Voice:
    def __init__(self, quiet):
        self.on = (not quiet) and shutil.which("say") is not None

    def say(self, text, wait=False):
        print(f"\n   🔊 {text}")
        if self.on:
            p = subprocess.Popen(["say", "-v", "Meijia", "-r", "200", text],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if wait:
                p.wait()


# ---------------- 背景讀序列埠 ----------------
class Reader(threading.Thread):
    """整個 session 連續讀 CSI 寫進 csi.csv；同時記下每筆的時間和 A 的流水號，用來算每個區塊的掉包。"""

    def __init__(self, ser, path, comment):
        super().__init__(daemon=True)
        self.ser, self.path, self.comment = ser, path, comment
        self.ts, self.ids = [], []
        self.gains = Counter()
        self.events = []          # (time, 文字)：B 開機、增益鎖定
        self.stop_evt = threading.Event()
        self.error = None

    def run(self):
        import serial
        parser = CSIParser()
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(f"# {self.comment}\n")
            f.write("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n")
            buf, last_flush = [], time.time()
            while not self.stop_evt.is_set():
                try:
                    line = self.ser.readline().decode(errors="ignore")
                except serial.SerialException as e:
                    self.error = str(e)
                    break
                if not line:
                    continue
                if "gain locked" in line or "ESP-ROM" in line:
                    self.events.append((time.time(), line.strip()))
                info = parser.feed(line)
                if info is None:
                    continue
                t = time.time()
                buf.append(f"{t:.4f},{info['local_timestamp']},{info['id']},{info['rssi']},"
                           f"{info['agc_gain']},{info['fft_gain']},{info['comp_gain']},"
                           f"{' '.join(map(str, info['raw']))}\n")
                self.ts.append(t)
                self.ids.append(info["id"] if info["id"] is not None else -1)
                self.gains[(info["agc_gain"], info["fft_gain"])] += 1
                if len(buf) >= 200 or t - last_flush > 2:
                    f.writelines(buf)
                    f.flush()
                    buf.clear()
                    last_flush = t
            f.writelines(buf)

    def stats(self, t0, t1):
        """t0～t1 這段時間的筆數/秒和掉包率（用 A 的流水號；A 重開時流水號歸零，那一下不算）"""
        n_all = min(len(self.ts), len(self.ids))
        i0 = bisect.bisect_left(self.ts, t0, 0, n_all)
        i1 = bisect.bisect_right(self.ts, t1, 0, n_all)
        ids = [x for x in self.ids[i0:i1] if x >= 0]
        gaps = sum(d - 1 for d in (b - a for a, b in zip(ids, ids[1:])) if 1 < d < 1000)
        loss = 100 * gaps / (len(ids) + gaps) if len(ids) > 1 else float("nan")
        return (i1 - i0) / max(t1 - t0, 1e-6), loss

    def recent_rate(self, sec=2.0):
        now = time.time()
        return self.stats(now - sec, now)[0]


# ---------------- 主程式 ----------------
def reset_b(ser, reader, voice):
    """用 RTS 重開 B（等於按 RST），等它重新校正並鎖定增益。和 b_reset.py 同一招。"""
    n_before = len(reader.events)
    try:
        ser.dtr = False          # IO0 保持高 → 正常開機
        ser.rts = True           # EN 拉低 = 按住 RST
        time.sleep(0.1)
        ser.rts = False
    except Exception as e:   # USB 斷線時 ioctl 會丟 OSError（Errno 6 Device not configured）
        voice.say("序列埠斷線")
        print(f"   ✗ 重開 B 失敗，序列埠斷線：{e}")
        return None
    t_reset = time.time()
    print("   已重開 B，等待增益鎖定…（浴室要沒人、不要碰板子）")
    while time.time() - t_reset < 10:
        for t, text in reader.events[n_before:]:
            m = re.search(r"gain locked: agc_gain (\d+), fft_gain (-?\d+)", text)
            if m:
                agc, fft = int(m.group(1)), int(m.group(2))
                print(f"   ✓ 增益已鎖定：agc_gain {agc}, fft_gain {fft}（{t - t_reset:.1f} 秒）")
                return {"time": datetime.fromtimestamp(t).isoformat(timespec="seconds"),
                        "agc_gain": agc, "fft_gain": fft}
        time.sleep(0.1)
    voice.say("接收端沒有鎖定增益")
    print("   ✗ 10 秒內沒看到 gain locked：檢查 A 有沒有電、B 的 USB 線")
    return None


def gain_ok(lock, expect, tol):
    """expect = (agc, fft)，tol = (agc 容許差, fft 容許差)；expect 是 None 就不檢查"""
    if expect is None:
        return True
    return abs(lock["agc_gain"] - expect[0]) <= tol[0] and abs(lock["fft_gain"] - expect[1]) <= tol[1]


def reset_b_checked(ser, reader, voice, expect, tol, tries=3):
    """重開 B，增益和預期差太多就再重開（最多 tries 次）。
    為什麼：S02 開頭鎖到 agc 35 / fft +24（平常 44～47 / −26～−34），那場沒人時雜訊大 50%、坐馬桶掉包 43%。
    回傳 (lock, 所有嘗試)；全部都偏離時問使用者要不要照樣錄。"""
    locks = []
    for k in range(tries):
        lock = reset_b(ser, reader, voice)
        if lock is None:
            return None, locks
        locks.append(lock)
        if gain_ok(lock, expect, tol):
            return lock, locks
        print(f"   ⚠ 增益 {lock['agc_gain']}/{lock['fft_gain']} 和預期 {expect[0]}/{expect[1]} 差太多"
              f"（容許 ±{tol[0]}/±{tol[1]}）" + ("，重新校正…" if k < tries - 1 else ""))
        if k < tries - 1:
            voice.say("增益不正常，重新校正")
            time.sleep(1.0)
    voice.say("增益一直不正常")
    ans = input(f"   重開 {tries} 次增益都偏離。c = 照樣錄（會記在 meta.json）、q = 結束：").strip().lower()
    return (locks[-1] if ans == "c" else None), locks


def countdown(sec, voice):
    """按 Enter 之後，給受試者從門外的筆電走進浴室、就定位的時間。
    不受 --speed 影響；這段 CSI 照錄，但不寫進 labels.csv（沒標籤 = 不拿來訓練）。"""
    voice.say(f"準備，{sec:.0f} 秒後開始")
    t_end = time.time() + sec
    spoken, shown = set(), None
    while (left := t_end - time.time()) > 0:
        for n in (3, 2, 1):
            if left <= n and n not in spoken:
                spoken.add(n)
                voice.say(str(n))
        if left > 3 and int(left) != shown:      # 每秒更新一次就好
            shown = int(left)
            print(f"\r   準備中，剩 {left:4.0f} 秒   ", end="", flush=True)
        time.sleep(0.1)
    print()


def run_block(steps, speed, voice, reader, show):
    """照腳本跑一個區塊。每一步的開始與結束時間都從區塊開始時間累加，不會越跑越偏。"""
    rows, rep = [], Counter()
    t0 = time.time()
    cum = 0.0
    total = sum(s.sec for s in steps) * speed
    for k, st in enumerate(steps, 1):
        dur = max(st.sec * speed, 0.05)
        t_s, t_e = t0 + cum, t0 + cum + dur
        cum += dur
        if st.cue:
            voice.say(st.cue)
        rep[st.detail] += 1
        last = 0
        while (now := time.time()) < t_e:
            if show and now - last >= 0.5:
                rate = reader.recent_rate() if reader else float("nan")
                print(f"\r   [{k}/{len(steps)}] {st.label:<10} 這步剩 {t_e - now:4.0f} 秒｜"
                      f"區塊剩 {t0 + total - now:4.0f} 秒｜{rate:5.1f} 筆/秒   ", end="", flush=True)
                last = now
            time.sleep(min(0.05, max(t_e - now, 0)))
        rows.append({"t_start": f"{t_s:.3f}", "t_end": f"{t_e:.3f}", "label": st.label,
                     "detail": st.detail, "rep": rep[st.detail], "cue": st.cue or ""})
    print()
    return t0, t0 + cum, rows


def git_rev():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bath", required=True, help="浴室代號，例如 school（不同浴室的資料不能混用）")
    ap.add_argument("--session", required=True, help="session 代號，例如 S01")
    ap.add_argument("--subjects", default="P1", help="受試者代號，用逗號分開，例如 P1,P2,P3（不要寫真名）")
    ap.add_argument("--blocks", default="", help="只錄這些區塊：empty,daily,hard,fall_dry,fall_shower（補錄用）")
    ap.add_argument("--note", default="", help="備註（擺位、門、衣服等）")
    ap.add_argument("-p", "--port", default="/dev/cu.usbserial-A5069RR4")
    ap.add_argument("-b", "--baud", type=int, default=1500000)
    ap.add_argument("--speed", type=float, default=1.0, help="時間倍率；< 1 是試跑，資料存到 _test")
    ap.add_argument("--prep", type=float, default=15, help="有人的區塊按 Enter 後的準備秒數（走進浴室就定位；不受 --speed 影響、不標標籤）")
    ap.add_argument("--no-serial", action="store_true", help="不接板子，只試流程")
    ap.add_argument("--no-reset", action="store_true", help="開頭沒人時不要重開 B（已經另外跑過 b_reset.py）")
    ap.add_argument("--daily-use", type=int, default=0, metavar="輪數",
                    help="決賽 W3 日常使用：每位受試者錄幾輪（每輪約 11 分鐘），不錄困難動作與跌倒；session 用 S04a、S04b…")
    ap.add_argument("--quiet", action="store_true", help="不出聲（只顯示在螢幕上）")
    ap.add_argument("--layout", choices=["bathroom", "table"], default="bathroom",
                    help="table：決賽展示的桌子擺位（A 在桌子最左、B 在最右，跌倒在桌子前面左／中／右）")
    ap.add_argument("--expect-gain", default="", help="預期的增益 agc/fft，例如 46/-31；開頭校正偏離太多就自動重開（最多 3 次）")
    ap.add_argument("--gain-tol", default="5/10", help="容許差 agc/fft（預設 5/10）")
    args = ap.parse_args()
    expect = tuple(int(v) for v in args.expect_gain.split("/")) if args.expect_gain else None
    tol = tuple(int(v) for v in args.gain_tol.split("/"))

    subjects = [s.strip() for s in args.subjects.split(",") if s.strip()]
    only = [b.strip() for b in args.blocks.split(",") if b.strip()]
    plan = build_plan(subjects, only, args.daily_use, args.layout)
    test = args.speed != 1.0 or args.no_serial
    voice = Voice(args.quiet)

    day = datetime.now().strftime("%Y%m%d")
    out = os.path.join("data", "raw", args.bath, f"{args.session}_{day}" + ("_test" if test else ""))
    if os.path.exists(out):
        out += datetime.now().strftime("_%H%M%S")
    os.makedirs(out)
    meta = {"bath": args.bath, "session": args.session, "subjects": subjects, "note": args.note,
            "start": datetime.now().isoformat(timespec="seconds"), "speed": args.speed, "prep": args.prep, "test": test,
            "firmware": "csi_recv_custom", "git": git_rev(), "port": args.port, "baud": args.baud,
            "daily_use": args.daily_use, "layout": args.layout, "gain_locks": [], "expect_gain": args.expect_gain or None, "unexpected_reboots": [], "blocks": []}
    labels = []

    def save():
        with open(os.path.join(out, "labels.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["t_start", "t_end", "label", "detail", "subject",
                                              "block", "rep", "cue", "bad"])
            w.writeheader()
            w.writerows(labels)
        with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    ser = reader = None
    if not args.no_serial:
        import serial
        ser = serial.Serial(args.port, args.baud, timeout=0.2)
        reader = Reader(ser, os.path.join(out, "csi.csv"),
                        f"name={args.session} bath={args.bath} subjects={','.join(subjects)} "
                        f"note={args.note} start={meta['start']}")
        reader.start()
        t_wait = time.time()
        while len(reader.ts) < 50 and time.time() - t_wait < 4:
            time.sleep(0.1)
        if len(reader.ts) < 50:
            reader.stop_evt.set()
            ser.close()
            raise SystemExit("✗ 4 秒內沒收到 CSI：檢查 A 有沒有電（行動電源會自動斷電）、B 的 USB 線")
        time.sleep(max(0.0, t_wait + 2.5 - time.time()))  # 至少收滿 2 秒再算，不然 recent_rate 會被低估
        rate, loss = reader.stats(time.time() - 2.0, time.time())
        print(f"✓ CSI 正常：{rate:.0f} 筆/秒，掉包 {loss:.1f}%")

    total_min = sum(sum(s.sec for s in st) for _, _, st in plan) * args.speed / 60
    print(f"存到 {out}/")
    print(f"共 {len(plan)} 個區塊，動作時間約 {total_min:.0f} 分鐘（不含區塊之間的準備）"
          + ("  ⚠ 試跑模式，資料不能拿來訓練" if test else "") + "\n")

    n_events_seen = 0
    try:
        for i, (bname, subj, steps) in enumerate(plan, 1):
            secs = sum(s.sec for s in steps) * args.speed
            print("=" * 64)
            print(f"[{i}/{len(plan)}] {bname}" + (f"｜受試者 {subj}" if subj else "") + f"（{secs:.0f} 秒）")
            info = BLOCK_INFO.get(("t_" + bname) if (args.layout == "table" and bname.startswith("empty")) else bname, "")
            print(f"   {info}")
            while True:
                ans = input("   準備好按 Enter（r = 重新校正增益，浴室要沒人；s = 跳過；q = 結束）：").strip().lower()
                if ans == "r" and ser:
                    lock, locks = reset_b_checked(ser, reader, voice, expect, tol)
                    meta["gain_locks"].extend(locks)
                    n_events_seen = len(reader.events)
                    save()
                    continue
                break
            if ans == "q":
                break
            if ans == "s":
                continue
            if reader and not reader.is_alive():   # 等 Enter 的時候 USB 斷過線 → 讀取執行緒已經停了
                voice.say("序列埠斷線")
                print(f"   ✗ 序列埠斷線（{reader.error}）：B 的 USB 線鬆了或被扯到，B 也會因此斷電重開。\n"
                      "     前面錄好的區塊都已存檔。接好線、固定好之後重新執行，用 --subjects / --blocks 補錄沒錄到的區塊；\n"
                      "     補錄時所有人先離開浴室，在第一個提示輸入 r 重新校正增益")
                break
            if bname == "empty_start" and ser and not args.no_reset:
                lock, locks = reset_b_checked(ser, reader, voice, expect, tol)
                meta["gain_locks"].extend(locks)
                n_events_seen = len(reader.events)
                save()
                if lock is None:
                    break
                time.sleep(1.0)

            aborted = False
            try:
                if not bname.startswith("empty") and args.prep > 0:
                    countdown(args.prep, voice)
                t0, t1, rows = run_block(steps, args.speed, voice, reader, show=True)
            except KeyboardInterrupt:
                aborted, t1, rows = True, time.time(), []
                print("\n   ⏹ 這個區塊中斷了（標成作廢）")
            voice.say("這個區塊結束")

            block = {"block": bname, "subject": subj or "", "index": i}
            reboot = False
            if reader:
                rate, loss = reader.stats(t0 if not aborted else t1 - 1, t1)
                block.update(rate=round(rate, 1), loss=None if loss != loss else round(loss, 2))
                new_events = reader.events[n_events_seen:]
                n_events_seen = len(reader.events)
                if new_events:
                    reboot = True
                    meta["unexpected_reboots"].append([datetime.fromtimestamp(t).isoformat(timespec="seconds")
                                                       for t, _ in new_events])
                if not reader.is_alive():          # 區塊進行中 USB 斷線 → 這個區塊的資料不完整
                    reboot = True
                    print(f"   ✗ 區塊進行中序列埠斷線（{reader.error}）")
                print(f"   這個區塊：{rate:.1f} 筆/秒，掉包 {loss:.1f}%")
                if rate < 70:
                    print("   ⚠ 筆數偏低：檢查 A 的電源")
                if loss > 10:
                    print("   ⚠ 掉包超過 10%：附近有串流或干擾？考慮重錄")
                if reboot:
                    voice.say("接收端重新開機了")
                    print("   ⚠ B 在這個區塊中重開了（增益重新校正，當時浴室有人）→ 已自動標成作廢。\n"
                          "     請所有人離開浴室，在下一個提示輸入 r 重新校正，再用 --blocks 補錄這個區塊")
            bad = aborted or reboot
            if not bad:
                ans = input("   這個區塊 OK 嗎？Enter = OK，x = 作廢（之後補錄）：").strip().lower()
                bad = ans == "x"
            block["bad"] = bad
            meta["blocks"].append(block)
            for r in rows:
                r.update(subject=subj or "", block=bname, bad=int(bad))
            labels.extend(rows)
            save()
    except KeyboardInterrupt:
        print("\n已中止")
    finally:
        if reader:
            reader.stop_evt.set()
            reader.join(timeout=2)
            meta["gains_seen"] = {f"{a}/{f}": n for (a, f), n in reader.gains.items()}
            meta["packets"] = len(reader.ts)
            if reader.error:
                meta["serial_error"] = reader.error
                print(f"⚠ 序列埠錯誤：{reader.error}")
        if ser:
            ser.close()
        meta["end"] = datetime.now().isoformat(timespec="seconds")
        save()

    # 總結
    good = [r for r in labels if not r["bad"]]
    secs = Counter()
    for r in good:
        secs[r["label"]] += float(r["t_end"]) - float(r["t_start"])
    n_fall = sum(1 for r in good if r["label"] == "fall")
    n_bad = sum(1 for b in meta["blocks"] if b["bad"])
    print("\n" + "=" * 64)
    print(f"完成：{len(meta['blocks'])} 個區塊（作廢 {n_bad} 個），跌倒 {n_fall} 次")
    print("各類別秒數：" + "、".join(f"{k} {v:.0f}" for k, v in sorted(secs.items())))
    if n_bad:
        print("作廢的區塊：" + "、".join(f"{b['block']}({b['subject']})" for b in meta["blocks"] if b["bad"]))
    if args.daily_use:
        print(f"分析（凍結模型，不訓練）：python ml/daily_use.py {out}")
    else:
        print(f"檢查：python tools/check_session.py {out}")


if __name__ == "__main__":
    main()
