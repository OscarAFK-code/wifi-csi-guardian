"""
event_store.py — 事件紀錄（W4-1）：把即時系統的狀態變化寫進本機 SQLite（data/events.db，不進 git）

比喻：像門口的簽到簿，不是每 0.5 秒拍一張照，而是「狀態換了才寫一行」：幾點幾分開始、幾點幾分結束、是什麼狀態。

事件契約（Event Schema v1，完整說明 docs/architecture/event_schema.md；改格式要一起改 event_schema.json 與 tests/test_event_schema.py）：
  event_id       字串（uuid4）
  device_id      字串，例如 "bath-01"
  type           empty 無人 / active 活動 / still 靜止 / lying 躺地 / fall_alert 疑似跌倒 / unavailable 無法判定
  start_ts       Unix 秒（UTC）
  end_ts         Unix 秒；還在進行中的事件是 NULL；fall_alert 是瞬間事件，end_ts = start_ts
  confidence     0～1：狀態事件 = 活動模型機率的平均；fall_alert = 跌倒機率；unavailable = NULL
  quality        JSON：quality_gate.Quality.as_dict()（pkt_rate、loss、noise_ratio、gap_s、state）
  model_version  字串，例如 "rf_S01+S02_to_S03+S03b" / "booth-rule" / "sim-1"
  notified       0/1：有沒有推播給家屬
  review_status  pending 待確認 / confirmed 確認 / false_alarm 誤報（只對 fall_alert 有意義）
  source         live 即時 / replay 重播展示 / simulated 模擬資料（儀表板一律標示來源）
"""
import json
import os
import sqlite3
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "events.db")
STATUS_PATH = os.path.join(ROOT, "data", "live_status.json")

TYPES = ["empty", "active", "still", "lying", "fall_alert", "unavailable"]
ZH = {"empty": "無人", "active": "活動", "still": "靜止", "lying": "躺地",
      "fall_alert": "疑似跌倒", "unavailable": "無法判定"}
OCCUPIED = {"active", "still", "lying", "fall_alert"}       # 算「有人在浴室」的事件
SOURCES = {"live": "即時", "replay": "重播展示", "simulated": "模擬資料"}
ALL = "all"                 # 儀表板預設：所有來源的紀錄放在同一條時間軸（每筆事件仍保留自己的 source）
VIEWS = {**SOURCES, ALL: "全部紀錄"}   # 查詢可以用的來源（ALL 只是檢視方式，不會寫進事件）

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('empty','active','still','lying','fall_alert','unavailable')),
  start_ts REAL NOT NULL,
  end_ts REAL,
  confidence REAL,
  quality TEXT,
  model_version TEXT,
  notified INTEGER NOT NULL DEFAULT 0,
  review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','confirmed','false_alarm')),
  source TEXT NOT NULL CHECK (source IN ('live','replay','simulated'))
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events (source, start_ts);
CREATE TABLE IF NOT EXISTS reports (
  date TEXT NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL, method TEXT NOT NULL,
  model TEXT, problems TEXT, created_ts REAL NOT NULL,
  PRIMARY KEY (date, source)
);
"""


def connect(path=DB_PATH):
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def insert(con, ev):
    """ev：dict，欄位同上；缺的用預設值"""
    row = {"event_id": str(uuid.uuid4()), "device_id": "bath-01", "end_ts": None, "confidence": None,
           "quality": None, "model_version": None, "notified": 0, "review_status": "pending"}
    row.update(ev)
    if isinstance(row["quality"], dict):
        row["quality"] = json.dumps(row["quality"], ensure_ascii=False)
    con.execute("INSERT INTO events VALUES (:event_id,:device_id,:type,:start_ts,:end_ts,:confidence,:quality,"
                ":model_version,:notified,:review_status,:source)", row)
    con.commit()
    return row["event_id"]


def fetch(con, source, t0, t1):
    """和 [t0, t1) 有重疊的事件（進行中的事件 end_ts 當成現在）"""
    now = time.time()
    if source == ALL:
        rows = con.execute("SELECT * FROM events WHERE start_ts < ? AND COALESCE(end_ts, ?) >= ? "
                           "ORDER BY start_ts", (t1, now, t0)).fetchall()
    else:
        rows = con.execute("SELECT * FROM events WHERE source=? AND start_ts < ? AND COALESCE(end_ts, ?) >= ? "
                           "ORDER BY start_ts", (source, t1, now, t0)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["quality"] = json.loads(d["quality"]) if d["quality"] else None
        out.append(d)
    return out


class StateTracker:
    """把每秒一次的觀察（活動狀態 + 品質）變成事件。

    去抖動：新狀態要連續出現 dwell 秒才算數，事件的開始時間回推到第一次看到它的時候。
    「無法判定」優先：品質閘門是 UNAVAILABLE 時，不管活動模型說什麼都記成 unavailable。
    """

    DWELL = {"unavailable": 0.0}          # 其他狀態用 default_dwell

    def __init__(self, con, source, model_version, device_id="bath-01", default_dwell=3.0,
                 status_path=None, mode=""):
        self.con, self.source, self.model_version = con, source, model_version
        self.device_id, self.default_dwell = device_id, default_dwell
        self.status_path, self.mode = status_path, mode
        self.cur = None          # 目前事件：dict(id, type, start, ps)
        self.pending = None      # (type, first_seen, ps)
        self.last_alarm = None
        self.last_obs = None     # 最後一次 observe 的 (ts, type, p, quality)：警報時立刻重寫狀態燈

    @staticmethod
    def classify(state, gate_state):
        if gate_state == "UNAVAILABLE":
            return "unavailable"
        if state in ("empty", "active", "still", "lying"):
            return state
        if state == "fall":           # 活動模型的「跌倒」類只代表 2 秒視窗；警報由兩段式跌倒模型決定
            return "active"
        return None                   # 校正中、展場模式（沒有活動模型）→ 不記狀態

    def observe(self, ts, state, p=None, quality=None):
        """ts：Unix 秒；state：活動模型輸出（CLASSES 之一或 None）；quality：Quality.as_dict() 或 None"""
        gate_state = (quality or {}).get("state")
        typ = self.classify(state, gate_state)
        self._write_status(ts, typ, p, quality)
        if typ is None:
            return
        if self.cur is not None and typ == self.cur["type"]:
            self.pending = None
            if p is not None:
                self.cur["ps"].append(p)
            return
        if self.pending is None or self.pending[0] != typ:
            self.pending = (typ, ts, [] if p is None else [p])
        else:
            if p is not None:
                self.pending[2].append(p)
        dwell = self.DWELL.get(typ, self.default_dwell)
        if ts - self.pending[1] >= dwell:
            t0 = self.pending[1]
            self._close(t0)
            ps = self.pending[2]
            eid = insert(self.con, {"device_id": self.device_id, "type": typ, "start_ts": t0,
                                    "confidence": None if typ == "unavailable" or not ps else float(sum(ps) / len(ps)),
                                    "quality": quality, "model_version": self.model_version, "source": self.source})
            self.cur = {"id": eid, "type": typ, "start": t0, "ps": list(ps)}
            self.pending = None

    def alarm(self, ts, p, notified, quality=None):
        """兩段式跌倒模型發出警報 → 瞬間事件，並立刻更新狀態燈（不等下一秒）"""
        self.last_alarm = ts
        if self.last_obs is not None:
            self._write_status(*self.last_obs)
        return insert(self.con, {"device_id": self.device_id, "type": "fall_alert", "start_ts": ts, "end_ts": ts,
                                 "confidence": float(p), "quality": quality, "model_version": self.model_version,
                                 "notified": int(bool(notified)), "source": self.source})

    def _close(self, ts):
        if self.cur is None:
            return
        ps = self.cur["ps"]
        conf = None if self.cur["type"] == "unavailable" or not ps else float(sum(ps) / len(ps))
        self.con.execute("UPDATE events SET end_ts=?, confidence=? WHERE event_id=?", (ts, conf, self.cur["id"]))
        self.con.commit()
        self.cur = None

    def close(self, ts=None):
        self._close(time.time() if ts is None else ts)

    def _write_status(self, ts, typ, p, quality):
        """儀表板的狀態燈讀這個檔（每秒覆寫一次）"""
        self.last_obs = (ts, typ, p, quality)
        if not self.status_path:
            return
        st = {"ts": ts, "type": typ, "zh": ZH.get(typ, "校正中" if typ is None else typ), "p": p,
              "quality": quality, "last_alarm_ts": self.last_alarm, "source": self.source, "mode": self.mode}
        tmp = self.status_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, self.status_path)
