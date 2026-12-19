"""
daily_stats.py — 每日統計（W4-2）：從 data/events.db 算出一天的作息數字，全部是固定規則、沒有 AI

用法：
  python app/daily_stats.py --date 2026-12-14 --source simulated     # 印出 JSON
  python app/daily_stats.py --source simulated --last                 # 最新一天

輸出的 JSON 就是 LLM 報告唯一可以用的「事實」：報告裡出現的每個數字都必須能在這裡找到（daily_report.py 會檢查）
"""
import argparse
import json
import os
import sys
from datetime import date as Date
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from event_store import OCCUPIED, ROOT, SOURCES, VIEWS, connect, fetch  # noqa: E402

TZ = ZoneInfo("Asia/Taipei")
RULES_PATH = os.path.join(ROOT, "config", "daily_rules.yaml")
RULES_DEFAULT = {"night_start_h": 22, "night_end_h": 6, "merge_gap_s": 60, "min_visit_s": 20,
                 "baseline_days": 7, "min_baseline_days": 3, "long_stay_ratio": 2.0, "long_stay_min_minutes": 15,
                 "visits_ratio": 1.5, "visits_min_diff": 3, "night_extra": 2, "unavailable_warn_minutes": 30}


def load_rules(path=RULES_PATH):
    """平的 key: value yaml（不需要 PyYAML）"""
    r = dict(RULES_DEFAULT)
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                s = line.split("#", 1)[0].strip()
                if ":" in s:
                    k, v = (x.strip() for x in s.split(":", 1))
                    if k in r:
                        r[k] = float(v)
    return r


def day_range(d):
    t0 = datetime(d.year, d.month, d.day, tzinfo=TZ)
    return t0.timestamp(), (t0 + timedelta(days=1)).timestamp()


def hhmm(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%H:%M")


def visits_from_events(events, t0, t1, rules, now=None):
    """事件 → 一次一次的「進出」：連續的有人事件（中間無人 < merge_gap_s 就合併），裁到 [t0, t1)。
    「無法判定」不算有人也不算無人：不會把一次如廁切成兩次，也不會被算進停留時間"""
    now = now or datetime.now(TZ).timestamp()
    spans = []
    for e in events:
        if e["type"] not in OCCUPIED:
            continue
        a, b = max(e["start_ts"], t0), min(e["end_ts"] if e["end_ts"] is not None else now, t1)
        if b < a:
            continue
        if spans and a - spans[-1]["end"] < rules["merge_gap_s"]:
            spans[-1]["end"] = max(spans[-1]["end"], b)
            spans[-1]["types"].add(e["type"])
        else:
            spans.append({"start": a, "end": b, "types": {e["type"]}})
    return [s for s in spans if s["end"] - s["start"] >= rules["min_visit_s"]]


def is_night(ts, rules):
    h = datetime.fromtimestamp(ts, TZ).hour
    return h >= rules["night_start_h"] or h < rules["night_end_h"]


def _core(events, d, rules, now=None):
    t0, t1 = day_range(d)
    vs = visits_from_events(events, t0, t1, rules, now)
    mins = [(v["end"] - v["start"]) / 60 for v in vs]
    unavail = sum(max(0.0, min(e["end_ts"] or (now or t1), t1) - max(e["start_ts"], t0))
                  for e in events if e["type"] == "unavailable") / 60
    lying = sum(max(0.0, min(e["end_ts"] or (now or t1), t1) - max(e["start_ts"], t0))
                for e in events if e["type"] == "lying") / 60
    alerts = [e for e in events if e["type"] == "fall_alert" and t0 <= e["start_ts"] < t1]
    i_long = max(range(len(mins)), key=mins.__getitem__) if mins else None
    return {
        "visits": len(vs),
        "total_minutes": round(sum(mins), 1),
        "avg_minutes": round(sum(mins) / len(mins), 1) if mins else 0.0,
        "longest_minutes": round(mins[i_long], 1) if mins else 0.0,
        "longest_start": hhmm(vs[i_long]["start"]) if mins else None,
        "night_visits": sum(is_night(v["start"], rules) for v in vs),
        "fall_alerts": len(alerts),
        "fall_alert_times": [hhmm(e["start_ts"]) for e in alerts],
        "fall_alerts_false": sum(e["review_status"] == "false_alarm" for e in alerts),
        "lying_minutes": round(lying, 1),
        "unavailable_minutes": round(unavail, 1),
        "visit_list": [{"start": hhmm(v["start"]), "end": hhmm(v["end"]), "minutes": round(m, 1),
                        "night": is_night(v["start"], rules)} for v, m in zip(vs, mins)],
        "has_data": bool(events),
    }


def daily_stats(con, d, source="simulated", rules=None, now=None):
    """d：datetime.date；回傳一天的統計 + 和前 baseline_days 天平均的比較 + 規則判斷出的標記"""
    rules = rules or load_rules()
    t0, t1 = day_range(d)
    today = fetch(con, source, t0, t1)
    st = _core(today, d, rules, now)
    prev = []
    for k in range(1, int(rules["baseline_days"]) + 1):
        dd = d - timedelta(days=k)
        a, b = day_range(dd)
        ev = fetch(con, source, a, b)
        if ev:
            prev.append(_core(ev, dd, rules, now))
    base = None
    if len(prev) >= rules["min_baseline_days"]:
        n = len(prev)
        base = {"days": n,
                "visits": round(sum(p["visits"] for p in prev) / n, 1),
                "longest_minutes": round(sum(p["longest_minutes"] for p in prev) / n, 1),
                "avg_minutes": round(sum(p["avg_minutes"] for p in prev) / n, 1),
                "night_visits": round(sum(p["night_visits"] for p in prev) / n, 1)}
    out = {"date": d.isoformat(), "source": source, "source_zh": VIEWS[source],
           "night_window": f"{int(rules['night_start_h']):02d}:00–{int(rules['night_end_h']):02d}:00", **st,
           "baseline": base, "sources": sorted({e["source"] for e in today if e["start_ts"] >= t0} or {e["source"] for e in today})}
    out["flags"] = flags(out, rules)
    return out


def flags(s, rules):
    """依 config/daily_rules.yaml 標出值得家人注意的地方。每個標記的文字只用 s 裡已有的數字"""
    out = []
    if s["fall_alerts"]:
        out.append({"rule": "fall_alert", "level": "high",
                    "text": f"有 {s['fall_alerts']} 次疑似跌倒警報（{'、'.join(s['fall_alert_times'])}）"
                            + (f"，家屬已確認其中 {s['fall_alerts_false']} 次是誤報" if s["fall_alerts_false"] else "")})
    if s["unavailable_minutes"] >= rules["unavailable_warn_minutes"]:
        out.append({"rule": "unavailable", "level": "info",
                    "text": f"設備有 {s['unavailable_minutes']:g} 分鐘無法判定，這段時間的紀錄不完整"})
    b = s["baseline"]
    if not b:
        return out
    if (s["longest_minutes"] >= rules["long_stay_min_minutes"]
            and s["longest_minutes"] >= rules["long_stay_ratio"] * max(b["longest_minutes"], 0.1)):
        out.append({"rule": "long_stay", "level": "medium",
                    "text": f"最長一次停留 {s['longest_minutes']:g} 分鐘（{s['longest_start']} 開始），"
                            f"平常最長約 {b['longest_minutes']:g} 分鐘"})
    r = rules["visits_ratio"]
    if abs(s["visits"] - b["visits"]) >= rules["visits_min_diff"] and \
            (s["visits"] >= r * b["visits"] or s["visits"] * r <= b["visits"]):
        out.append({"rule": "visits_change", "level": "medium",
                    "text": f"進出 {s['visits']} 次，平常約 {b['visits']:g} 次"})
    if s["night_visits"] - b["night_visits"] >= rules["night_extra"]:
        out.append({"rule": "night_more", "level": "medium",
                    "text": f"夜間（{s['night_window']}）進出 {s['night_visits']} 次，平常約 {b['night_visits']:g} 次"})
    return out


def available_dates(con, source):
    rows = con.execute("SELECT MIN(start_ts), MAX(start_ts) FROM events" + ("" if source == "all" else " WHERE source=?"),
                       () if source == "all" else (source,)).fetchone()
    if rows[0] is None:
        return []
    a, b = (datetime.fromtimestamp(x, TZ).date() for x in rows)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def main():
    ap = argparse.ArgumentParser(description="每日統計（固定規則）")
    ap.add_argument("--db", default=None)
    ap.add_argument("--source", default="simulated", choices=list(SOURCES))
    ap.add_argument("--date", help="YYYY-MM-DD；不給就用今天")
    ap.add_argument("--last", action="store_true", help="資料庫裡最新的一天")
    a = ap.parse_args()
    con = connect(a.db) if a.db else connect()
    if a.last:
        ds = available_dates(con, a.source)
        if not ds:
            sys.exit(f"資料庫裡沒有 {a.source} 的事件（模擬資料：python app/simulate_week.py）")
        d = ds[-1]
    else:
        d = Date.fromisoformat(a.date) if a.date else datetime.now(TZ).date()
    print(json.dumps(daily_stats(con, d, a.source), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
