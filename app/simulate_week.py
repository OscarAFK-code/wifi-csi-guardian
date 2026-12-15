"""
simulate_week.py — 產生「模擬資料」：一位長輩 14 天的浴室事件（W4 儀表板與報告的展示用）

⚠ 這不是真實量測。所有事件 source = "simulated"，儀表板與報告都會標「模擬資料」。
  作息參數是我們自己設定的示意值（早上盥洗、白天如廁、晚上洗澡、偶爾夜尿），不是統計資料。
用法：
  python app/simulate_week.py                     # 結束日 = 昨天，寫進 data/events.db（先清掉舊的模擬資料）
  python app/simulate_week.py --end 2026-12-18 --days 14 --seed 7
最後一天刻意放兩個「和平常不同」的情況，讓規則與報告有東西可以標：
  一次 40 分鐘左右的長停留、夜間多 2 次。倒數第 3 天放 1 次疑似跌倒警報（標成「誤報」，示範家屬回報）與一段無法判定。
"""
import argparse
import os
import random
import sys
from datetime import date as Date
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from daily_stats import TZ  # noqa: E402
from event_store import connect, insert  # noqa: E402

MODEL = "sim-1"
GOOD_Q = {"pkt_rate": 89.0, "loss": 0.02, "noise_ratio": 1.1, "gap_s": 0.0, "state": "OK"}


def _visit(rng, start, kind):
    """一次進浴室 → 幾段狀態（type, 秒數）"""
    if kind == "shower":
        return [("active", rng.uniform(60, 120)), ("active", rng.uniform(600, 1000)), ("still", rng.uniform(60, 180)),
                ("active", rng.uniform(60, 120))]
    if kind == "morning":
        return [("active", rng.uniform(120, 240)), ("still", rng.uniform(180, 420)), ("active", rng.uniform(60, 180))]
    if kind == "long":
        return [("active", 90), ("still", rng.uniform(2200, 2500)), ("active", 120)]
    if kind == "night":
        return [("active", rng.uniform(30, 60)), ("still", rng.uniform(90, 200)), ("active", rng.uniform(20, 50))]
    return [("active", rng.uniform(30, 90)), ("still", rng.uniform(90, 300)), ("active", rng.uniform(30, 90))]


def day_plan(rng, d, special):
    """一天的進出：(開始時間, 種類)"""
    at = lambda h, m: datetime(d.year, d.month, d.day, h, m, tzinfo=TZ) + timedelta(minutes=rng.uniform(-15, 15))  # noqa: E731
    plan = [(at(6, 50), "morning")]
    for h in sorted(rng.sample([9, 10, 11, 13, 14, 15, 16, 17, 19], rng.randint(4, 6))):
        plan.append((at(h, rng.randint(0, 50)), "toilet"))
    plan.append((at(20, 40), "shower"))
    if rng.random() < 0.5:
        plan.append((at(2, 30) + timedelta(minutes=rng.uniform(-40, 40)), "night"))
    if special == "anomaly":
        plan.append((at(3, 40), "night"))
        plan.append((at(23, 10), "night"))
        plan.append((at(15, 30), "long"))
    return sorted(plan)


def simulate(con, end, days=14, seed=7):
    rng = random.Random(seed)
    con.execute("DELETE FROM events WHERE source='simulated'")
    con.execute("DELETE FROM reports WHERE source='simulated'")
    con.commit()
    n = 0
    for k in range(days - 1, -1, -1):
        d = end - timedelta(days=k)
        special = "anomaly" if k == 0 else ("alert" if k == 2 else None)
        t_prev_end = datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp()
        for start, kind in day_plan(rng, d, special):
            t = max(start.timestamp(), t_prev_end + 120)
            insert(con, {"type": "empty", "start_ts": t_prev_end, "end_ts": t, "confidence": 0.9,
                         "quality": GOOD_Q, "model_version": MODEL, "source": "simulated"})
            for typ, sec in _visit(rng, t, kind):
                insert(con, {"type": typ, "start_ts": t, "end_ts": t + sec, "confidence": round(rng.uniform(0.55, 0.9), 2),
                             "quality": GOOD_Q, "model_version": MODEL, "source": "simulated"})
                t += sec
                n += 1
            t_prev_end = t
        if special == "alert":
            # 白天一次疑似跌倒警報（家屬確認是誤報）＋ 一段 35 分鐘的無法判定（模擬 B 的 USB 被碰到）
            ta = datetime(d.year, d.month, d.day, 10, 12, tzinfo=TZ).timestamp()
            insert(con, {"type": "fall_alert", "start_ts": ta, "end_ts": ta, "confidence": 0.46, "quality": GOOD_Q,
                         "model_version": MODEL, "notified": 1, "review_status": "false_alarm", "source": "simulated"})
            tu = datetime(d.year, d.month, d.day, 12, 5, tzinfo=TZ).timestamp()
            insert(con, {"type": "unavailable", "start_ts": tu, "end_ts": tu + 35 * 60, "quality":
                         {"pkt_rate": 0.0, "loss": 1.0, "noise_ratio": None, "gap_s": 35 * 60, "state": "UNAVAILABLE"},
                         "model_version": MODEL, "source": "simulated"})
        t_end = datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp() + 86400
        insert(con, {"type": "empty", "start_ts": t_prev_end, "end_ts": t_end, "confidence": 0.9,
                     "quality": GOOD_Q, "model_version": MODEL, "source": "simulated"})
    return n


def main():
    ap = argparse.ArgumentParser(description="產生模擬的一週浴室事件（標示為模擬資料）")
    ap.add_argument("--db", default=None)
    ap.add_argument("--end", help="最後一天 YYYY-MM-DD，預設昨天")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    end = Date.fromisoformat(a.end) if a.end else datetime.now(TZ).date() - timedelta(days=1)
    con = connect(a.db) if a.db else connect()
    n = simulate(con, end, a.days, a.seed)
    print(f"模擬資料：{end - timedelta(days=a.days - 1)} ～ {end}（{a.days} 天、{n} 段狀態）→ "
          f"{a.db or 'data/events.db'}（source = simulated）")


if __name__ == "__main__":
    main()
