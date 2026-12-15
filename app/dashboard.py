"""
dashboard.py — 家屬儀表板（W4-4）：本機網頁，不需要網路、不需要 streamlit

用法：
  python app/simulate_week.py          # 第一次：產生模擬的 14 天資料（會標「模擬資料」）
  python app/dashboard.py              # 開 http://127.0.0.1:8765 （--port、--no-browser、--llm none）
畫面：狀態燈（即時，含「無法判定」）、當天時間軸、近 7 天趨勢、作息報告（LLM 或規則版）、警報紀錄（家屬可標「誤報／確認」）
資料：data/events.db（即時系統 ml/realtime.py 寫入）、data/live_status.json（狀態燈）
只聽 127.0.0.1：同一台電腦才看得到，不會把長輩的資料開放到網路上。
"""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from datetime import date as Date
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from daily_report import get_report  # noqa: E402
from daily_stats import TZ, available_dates, day_range, daily_stats  # noqa: E402
from event_store import DB_PATH, SOURCES, STATUS_PATH, ZH, connect, fetch  # noqa: E402

HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")
LOCK = threading.Lock()


class API:
    """所有資料查詢都在這裡（和 HTTP 分開，方便測試）"""

    def __init__(self, db_path, llm_mode="auto", status_path=STATUS_PATH):
        self.db_path, self.llm_mode, self.status_path = db_path, llm_mode, status_path
        self.con = connect(db_path)

    def _date(self, q, source):
        if q.get("date"):
            return Date.fromisoformat(q["date"])
        if source == "simulated":
            ds = available_dates(self.con, source)
            if ds:
                return ds[-1]
        return datetime.now(TZ).date()

    def days(self, q):
        source = q.get("source", "simulated")
        return {"source": source, "dates": [d.isoformat() for d in available_dates(self.con, source)]}

    def day(self, q):
        source = q.get("source", "simulated")
        d = self._date(q, source)
        t0, t1 = day_range(d)
        ev = [{"type": e["type"], "zh": ZH[e["type"]], "start": max(e["start_ts"], t0) - t0,
               "end": (min(e["end_ts"] if e["end_ts"] is not None else time.time(), t1) - t0)}
              for e in fetch(self.con, source, t0, t1)]
        return {"stats": daily_stats(self.con, d, source), "events": ev}

    def week(self, q):
        source = q.get("source", "simulated")
        d = self._date(q, source)
        out = []
        for k in range(6, -1, -1):
            dd = d - timedelta(days=k)
            s = daily_stats(self.con, dd, source)
            out.append({"date": dd.isoformat(), "label": f"{dd.month}/{dd.day}", "visits": s["visits"],
                        "longest": s["longest_minutes"], "night": s["night_visits"], "alerts": s["fall_alerts"],
                        "has_data": s["has_data"], "flags": len(s["flags"])})
        return {"days": out}

    def report(self, q):
        source = q.get("source", "simulated")
        with LOCK:
            d = self._date(q, source)
            st = daily_stats(self.con, d, source)
        refresh = q.get("refresh") == "1"
        # 今天的資料還在累積、頁面每 30 秒更新一次：預設用規則版，按「用 LLM 重寫」才呼叫 LLM（不浪費額度）
        mode = self.llm_mode if (st["date"] != datetime.now(TZ).date().isoformat() or refresh) else "none"
        con = connect(self.db_path)          # 呼叫 LLM 可能要幾秒：用自己的連線，不擋住狀態燈的查詢
        try:
            return get_report(con, st, mode, refresh=refresh)
        finally:
            con.close()

    def alerts(self, q):
        source = q.get("source", "simulated")
        rows = self.con.execute("SELECT event_id, start_ts, confidence, notified, review_status FROM events "
                                "WHERE source=? AND type='fall_alert' ORDER BY start_ts DESC LIMIT 30",
                                (source,)).fetchall()
        return {"alerts": [{"id": r["event_id"], "time": datetime.fromtimestamp(r["start_ts"], TZ).strftime("%m/%d %H:%M:%S"),
                            "p": r["confidence"], "notified": bool(r["notified"]), "review": r["review_status"]}
                           for r in rows]}

    def status(self, q):
        if not os.path.exists(self.status_path):
            return {"running": False}
        with open(self.status_path, encoding="utf-8") as f:
            st = json.load(f)
        age = time.time() - st.get("ts", 0)
        st["age_s"] = age
        st["running"] = age < 10                       # 超過 10 秒沒更新 = 即時系統沒在跑
        st["recent_alarm"] = bool(st.get("last_alarm_ts")) and time.time() - st["last_alarm_ts"] < 300
        return st

    def review(self, body):
        if body.get("status") not in ("pending", "confirmed", "false_alarm"):
            raise ValueError("status 不正確")
        with LOCK:
            n = self.con.execute("UPDATE events SET review_status=? WHERE event_id=? AND type='fall_alert'",
                                 (body["status"], body.get("id"))).rowcount
            self.con.execute("DELETE FROM reports")         # 報告裡有「誤報幾次」，標記改了就重寫
            self.con.commit()
        return {"updated": n}


def make_handler(api):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _origins(self):
            port = self.server.server_address[1]
            return {f"127.0.0.1:{port}", f"localhost:{port}"}

        def _host_ok(self):
            # 擋 DNS rebinding：別的網域即使解析到 127.0.0.1，Host 也不會是這兩個
            return self.headers.get("Host", "") in self._origins()

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "host"})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if q.get("source") and q["source"] not in SOURCES:
                return self._send(400, {"error": "source"})
            if u.path in ("/", "/index.html"):
                with open(HTML, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            fn = {"/api/days": api.days, "/api/day": api.day, "/api/week": api.week, "/api/report": api.report,
                  "/api/alerts": api.alerts, "/api/status": api.status}.get(u.path)
            if fn is None:
                return self._send(404, {"error": "not found"})
            try:
                if u.path == "/api/report":
                    return self._send(200, fn(q))
                with LOCK:
                    return self._send(200, fn(q))
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            # 擋 CSRF：只收本頁送出的 JSON（別的網站送不出這個 Origin，送 application/json 也要先過 CORS 預檢）
            if not self._host_ok() or self.headers.get("Origin", "").removeprefix("http://") not in self._origins():
                return self._send(403, {"error": "origin"})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._send(415, {"error": "content-type"})
            if urlparse(self.path).path != "/api/review":
                return self._send(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length", 0))
                return self._send(200, api.review(json.loads(self.rfile.read(n) or b"{}")))
            except Exception as e:  # noqa: BLE001
                return self._send(400, {"error": f"{type(e).__name__}: {e}"})
    return H


def main():
    ap = argparse.ArgumentParser(description="家屬儀表板（本機網頁）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=None)
    ap.add_argument("--llm", default="auto", choices=["auto", "anthropic", "none"],
                    help="作息報告：auto 有裝 anthropic 就試 LLM（失敗自動用範本）；none 只用規則版")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--status", default=STATUS_PATH, help="狀態燈讀的檔案（測試用）")
    a = ap.parse_args()
    db = a.db or DB_PATH
    con = connect(db)
    if not available_dates(con, "simulated"):
        print("⚠ 資料庫裡沒有模擬資料：先跑 python app/simulate_week.py（展示用的一週，會標「模擬資料」）")
    con.close()
    api = API(db, a.llm, a.status)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(api))
    url = f"http://127.0.0.1:{a.port}/"
    print(f"家屬儀表板：{url}（Ctrl+C 結束）｜報告：{a.llm}")
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
