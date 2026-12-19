"""
dashboard.py — 家屬儀表板（W4-4）：本機網頁，不需要網路、不需要 streamlit

用法：
  python app/simulate_week.py          # 第一次：產生模擬的 14 天資料（會標「模擬資料」）
  python app/dashboard.py              # 開 http://127.0.0.1:8765 （--port、--no-browser、--llm none）
頁面：/ 首頁（產品介紹）；/app 儀表板（分頁：總覽／即時偵測／作息報告／一週紀錄／跌倒警報／設定）
      「即時偵測」頁：按鈕啟動／停止 ml/realtime.py（app/detector.py），畫 CSI 熱圖、動作指數、候選；
      偵測仍是另一個程式，儀表板當掉不影響跌倒警報
      網頁是 React（原始碼 web/），打包好的檔案在 app/web/ 並 commit：展場只要 Python，不需要 Node
      作息摘要由系統自動交給 LLM 寫（設定頁貼自己的金鑰）；沒設定時顯示規則版重點
資料：data/events.db（即時系統 ml/realtime.py 寫入）、data/live_status.json（狀態燈）
只聽 127.0.0.1：同一台電腦才看得到，不會把長輩的資料開放到網路上。
"""
import argparse
import hmac
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from datetime import date as Date
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm_settings  # noqa: E402
from detector import Detector  # noqa: E402
from daily_report import FAIL, facts, generate, get_llm, get_report, llm_failed  # noqa: E402
from daily_stats import TZ, available_dates, day_range, daily_stats  # noqa: E402
from event_store import DB_PATH, SOURCES, STATUS_PATH, VIEWS, ZH, connect, fetch  # noqa: E402

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")      # web/ 打包的結果（npm run build）
HTML = os.path.join(WEB, "app.html")
LANDING = os.path.join(WEB, "index.html")
ASSET_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
               ".png": "image/png", ".woff2": "font/woff2", ".ico": "image/x-icon"}
LOCK = threading.Lock()
RETRY_SEC = 120          # LLM 連不上之後，隔多久再試；今天的報告統計有變時，最多也是這麼久重寫一次


class API:
    """所有資料查詢都在這裡（和 HTTP 分開，方便測試）"""

    def __init__(self, db_path, llm_mode="auto", status_path=STATUS_PATH, settings_path=llm_settings.PATH, detector=None):
        self.db_path, self.llm_mode, self.status_path, self.settings_path = db_path, llm_mode, status_path, settings_path
        self.det = detector or Detector()
        self.con = connect(db_path)
        self._live = {}                      # 今天（即時）的報告：(日期, 來源) → (事實的雜湊, 報告, 產生時間)
        self._gen = threading.Lock()         # 同時只叫一次 LLM：重複的請求等前一個寫好，直接拿快取
        self._fail_at = 0.0                  # 上次 LLM 連不上的時間：之後 RETRY_SEC 秒內先不打（展場斷網時不要每頁卡 45 秒）

    def _date(self, q, source):
        if q.get("date"):
            return Date.fromisoformat(q["date"])
        if source in ("simulated", "all"):
            ds = available_dates(self.con, source)
            if ds:
                return ds[-1]
        return datetime.now(TZ).date()

    def days(self, q):
        source = q.get("source", "simulated")
        ds = available_dates(self.con, source)
        return {"source": source, "dates": [d.isoformat() for d in ds],
                "flags": {d.isoformat(): len(daily_stats(self.con, d, source)["flags"]) for d in ds}}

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

    def _llm(self):
        if self.llm_mode == "none":
            return None, None
        cfg = llm_settings.load(self.settings_path)
        if not cfg and not os.environ.get("ANTHROPIC_API_KEY"):
            return None, None                # 設定頁沒設定、也沒有環境變數金鑰：不要每次都去打一個一定失敗的 API
        llm = get_llm(self.llm_mode, self.settings_path)
        return llm, (llm_settings.describe(cfg) if cfg and llm else ("Anthropic Claude" if llm else None))

    def report(self, q):
        """系統主動用 LLM 改寫（不用按按鈕）。過去的日期：寫一次存進資料庫；
        今天（即時）：資料一直在變 → 統計有變才重寫，而且最多 2 分鐘一次，中間先給規則版"""
        source = q.get("source", "simulated")
        with LOCK:
            d = self._date(q, source)
            st = daily_stats(self.con, d, source)
        llm, by = self._llm()
        with self._gen:
            con = connect(self.db_path)      # 呼叫 LLM 可能要幾秒：用自己的連線，不擋住狀態燈的查詢
            try:
                # 剛連不上：先給規則版、不存，標成「LLM 失敗」讓網頁顯示「暫時連不上」；時間到了下一次請求就重試
                wait = llm is not None and time.time() - self._fail_at < RETRY_SEC
                use = None if wait else llm
                if st["date"] != datetime.now(TZ).date().isoformat():
                    rep = get_report(con, st, "none" if use is None else self.llm_mode,
                                     refresh=q.get("refresh") == "1", llm=use, store=not wait)
                else:
                    key, h = (st["date"], source), json.dumps(facts(st), sort_keys=True, ensure_ascii=False)
                    c = self._live.get(key)           # 只存成功（或沒通過數字核對）的版本，失敗的不存
                    if c and c[0] == h:
                        rep = c[1]
                    elif use is None or (c and time.time() - c[2] < RETRY_SEC):
                        rep = generate(st, None)
                        if c and use is not None:     # 數字剛變、還沒到重寫時間（不是失敗）
                            rep["problems"] = ["LLM 稍後更新：今天的數字剛變動"]
                    else:
                        rep = generate(st, use)
                        if not llm_failed(rep):
                            self._live[key] = (h, rep, time.time())
                if wait and rep.get("method") != "llm":
                    rep = {**rep, "problems": [f"{FAIL}：剛剛連不上，稍後自動再試"]}
                if use is not None and llm_failed(rep):
                    self._fail_at = time.time()
                elif use is not None and rep.get("method") == "llm":
                    self._fail_at = 0.0
            finally:
                con.close()
        return {**rep, "by": by if rep["method"] == "llm" else None, "llm_ready": llm is not None}

    # ---------------- 設定（LLM 供應商與金鑰） ----------------
    def settings(self, q):
        return llm_settings.public(llm_settings.load(self.settings_path))

    def save_settings(self, body):
        cfg = llm_settings.save(body, self.settings_path)
        with LOCK:
            self.con.execute("DELETE FROM reports")          # 換了 LLM：已存的報告重寫
            self.con.commit()
        self._live.clear()
        self._fail_at = 0.0                  # 換了設定：馬上重試
        return llm_settings.public(cfg)

    def test_settings(self, body):
        """用（還沒存的）設定試打一次；金鑰空白就用已存的"""
        cfg = dict(llm_settings.load(self.settings_path))
        prov = body.get("provider") or cfg.get("provider")
        if prov not in llm_settings.PROVIDERS:
            raise ValueError("請先選供應商")
        if prov != cfg.get("provider"):
            cfg = {"provider": prov}
        cfg["provider"] = prov
        cfg["model"] = str(body.get("model") or cfg.get("model") or llm_settings.PROVIDERS[prov]["default_model"]).strip()
        if body.get("api_key"):
            cfg["api_key"] = str(body["api_key"]).strip()
        llm = llm_settings.make_llm(cfg)
        if llm is None:
            raise ValueError("請填模型名稱和 API 金鑰")
        try:
            text, model = llm("你是連線測試。只回覆「連線成功」四個字。", "測試")
        except Exception as e:  # noqa: BLE001
            msg = str(e).replace(cfg.get("api_key") or "\0", "＊＊＊")[:160]
            return {"ok": False, "error": f"{type(e).__name__}: {msg}"}
        return {"ok": True, "model": model, "reply": text[:40]}

    def alerts(self, q):
        source = q.get("source", "simulated")
        rows = self.con.execute("SELECT event_id, start_ts, confidence, notified, review_status, source FROM events "
                                "WHERE type='fall_alert'" + ("" if source == "all" else " AND source=?")
                                + " ORDER BY start_ts DESC LIMIT 30", () if source == "all" else (source,)).fetchall()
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


# ---------------- 區網模式（--lan）：手機在同一個 Wi-Fi 下看儀表板 ----------------
# 這台 Mac 自己（127.0.0.1）照舊不用通行碼；其他裝置要先輸入通行碼，通過後發一個 cookie。
LAN_COOKIE = "guardian_k"
PASS_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"     # 去掉 0/o、1/l/i，手機好打


def lan_ip():
    """這台電腦在區網的 IP（不會真的送封包出去）"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def new_passcode(n=6):
    return "".join(secrets.choice(PASS_CHARS) for _ in range(n))


LAN_CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "lan.local.json")


def lan_passcode(path=LAN_CFG, renew=False):
    """通行碼存在 config/lan.local.json（不進 git）：重開儀表板沿用同一組，已登入的手機不用重打；--new-passcode 換一組"""
    if not renew:
        try:
            with open(path, encoding="utf-8") as f:
                code = json.load(f).get("passcode", "")
            if len(code) >= 6 and all(c in PASS_CHARS for c in code):
                return code
        except (OSError, ValueError, AttributeError):
            pass
    code = new_passcode()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"passcode": code}, f)
    return code


LOGIN_PAGE = """<!doctype html><html lang="zh-Hant-TW"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>浴室守護｜輸入通行碼</title>
<style>body{margin:0;font:17px/1.6 -apple-system,"PingFang TC",sans-serif;background:#f4f1ea;color:#1d2b3a;display:grid;place-items:center;min-height:100vh}
form{box-sizing:border-box;background:#fff;padding:28px 24px;border-radius:18px;width:min(340px,calc(100vw - 32px));box-shadow:0 6px 30px #0001}
h1{font-size:20px;margin:0 0 6px}p{margin:0 0 16px;color:#5b6b7a;font-size:15px}
input{width:100%;box-sizing:border-box;font-size:24px;letter-spacing:.3em;text-align:center;padding:10px;border:1.5px solid #c9d3de;border-radius:12px}
button{margin-top:14px;width:100%;font-size:17px;padding:12px;border:0;border-radius:12px;background:#2c4f7c;color:#fff}
.err{color:#b3261e;margin-top:10px;font-size:15px}</style></head><body>
<form method="get" action="/login"><h1>浴室守護</h1><p>請輸入電腦上顯示的 6 碼通行碼</p>
<input type="hidden" name="next" value="%NEXT%"><input name="k" autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="12" autofocus>
<button>進入</button>%ERR%</form></body></html>"""


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # 手機／瀏覽器在回應送完前離開頁面 → BrokenPipe；不影響功能，不要洗版
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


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
            out = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if getattr(self.server, "lan_ip", None):
                out.add(f"{self.server.lan_ip}:{port}")    # 區網模式：手機用 IP 連進來（IP 不會被 DNS rebinding）
            return out

        def _host_ok(self):
            # 擋 DNS rebinding：別的網域即使解析到 127.0.0.1，Host 也不會是這幾個
            return self.headers.get("Host", "") in self._origins()

        def _local(self):
            return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

        def _authed(self):
            """這台 Mac 自己不用通行碼；其他裝置要有正確的 cookie"""
            code = getattr(self.server, "passcode", None)
            if self._local() or not code:
                return self._local()
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == LAN_COOKIE and hmac.compare_digest(v.encode(), code.encode()):
                    return True
            return False

        def _login(self, q, path="/app"):
            code = getattr(self.server, "passcode", None)
            given = (q.get("k") or "").strip().lower()
            nxt = q.get("next") or path                # 輸入通行碼後回到原本要開的頁面（只收站內的幾個頁面）
            nxt = nxt if nxt in ("/", "/index.html", "/app", "/app/") else "/app"
            if code and given and hmac.compare_digest(given.encode(), code.encode()):
                self.send_response(303)
                self.send_header("Set-Cookie", f"{LAN_COOKIE}={code}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400")
                self.send_header("Location", nxt)
                self.end_headers()
                return None
            if given:
                time.sleep(1.0)                    # 猜錯慢一點，不能一秒猜幾千次
            err = '<p class="err">通行碼不對，再試一次</p>' if given else ""
            return self._send(401 if given else 200, LOGIN_PAGE.replace("%ERR%", err).replace("%NEXT%", nxt).encode(),
                              "text/html; charset=utf-8")

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "host"})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self._authed():
                if u.path.startswith("/api/") or u.path.startswith("/assets/"):
                    return self._send(401, {"error": "passcode"})
                return self._login(q, u.path)
            if u.path == "/login":                 # 已經通過（或本機）：直接進儀表板
                self.send_response(303)
                self.send_header("Location", "/app")
                self.end_headers()
                return None
            if q.get("source") and q["source"] not in VIEWS:
                return self._send(400, {"error": "source"})
            page = {"/": LANDING, "/index.html": LANDING, "/app": HTML, "/app/": HTML}.get(u.path)
            if page:
                if not os.path.exists(page):
                    return self._send(503, "網頁還沒打包：cd web && npm install && npm run build".encode(), "text/plain; charset=utf-8")
                with open(page, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path.startswith("/assets/"):
                # 只送 app/web/assets/ 底下的檔案：檔名只能是英數、底線、連字號、點（擋 ../ 之類的路徑）
                name = u.path[len("/assets/"):]
                ext = os.path.splitext(name)[1]
                path = os.path.join(WEB, "assets", name)
                if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or ".." in name or ext not in ASSET_TYPES or not os.path.isfile(path):
                    return self._send(404, {"error": "not found"})
                with open(path, "rb") as f:
                    return self._send(200, f.read(), ASSET_TYPES[ext])
            if u.path == "/api/lan":                # 手機網址與通行碼：能進到這裡的人都已經通過通行碼（或是這台 Mac）
                ip, code = getattr(self.server, "lan_ip", None), getattr(self.server, "passcode", None)
                if not (ip and code):
                    return self._send(200, {"enabled": False})
                port = self.server.server_address[1]
                return self._send(200, {"enabled": True, "url": f"http://{ip}:{port}/", "passcode": code})
            fn = {"/api/days": api.days, "/api/day": api.day, "/api/week": api.week, "/api/report": api.report,
                  "/api/alerts": api.alerts, "/api/status": api.status, "/api/settings": api.settings,
                  "/api/live": api.det.live, "/api/detect": api.det.status}.get(u.path)
            if fn is None:
                return self._send(404, {"error": "not found"})
            try:
                if u.path in ("/api/report", "/api/live", "/api/detect"):    # 不碰資料庫：不用排隊等鎖
                    return self._send(200, fn(q))
                with LOCK:
                    return self._send(200, fn(q))
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            # 擋 CSRF：只收本頁送出的 JSON（別的網站送不出這個 Origin，送 application/json 也要先過 CORS 預檢）
            if not self._host_ok() or self.headers.get("Origin", "").removeprefix("http://") not in self._origins():
                return self._send(403, {"error": "origin"})
            if not self._authed():
                return self._send(401, {"error": "passcode"})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._send(415, {"error": "content-type"})
            fn = {"/api/review": api.review, "/api/settings": api.save_settings,
                  "/api/settings/test": api.test_settings,
                  "/api/detect/start": api.det.start, "/api/detect/stop": api.det.stop}.get(urlparse(self.path).path)
            if fn is None:
                return self._send(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n > 10000:
                    raise ValueError("內容太長")
                return self._send(200, fn(json.loads(self.rfile.read(n) or b"{}")))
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
    ap.add_argument("--detect-python", default=sys.executable,
                    help="「即時偵測」頁啟動 ml/realtime.py 用的 Python（要裝 numpy、scikit-learn；預設和儀表板同一個）")
    ap.add_argument("--live-json", default=None, help="即時畫面檔（預設 data/live_frame.json；測試用）")
    ap.add_argument("--lan", action="store_true",
                    help="讓同一個 Wi-Fi 的手機也能看（要輸入啟動時顯示的 6 碼通行碼；這台 Mac 自己不用）")
    ap.add_argument("--new-passcode", action="store_true", help="區網模式換一組新的通行碼（之前登入的手機要重新輸入）")
    a = ap.parse_args()
    db = a.db or DB_PATH
    con = connect(db)
    if not available_dates(con, "simulated"):
        print("⚠ 資料庫裡沒有模擬資料：先跑 python app/simulate_week.py（展示用的一週，會標「模擬資料」）")
    con.close()
    det = Detector(python=a.detect_python, **({"live_path": a.live_json} if a.live_json else {}))
    api = API(db, a.llm, a.status, detector=det)
    ip = lan_ip() if a.lan else None
    if a.lan and not ip:
        print("⚠ 找不到區網 IP（沒連 Wi-Fi？）→ 只開本機")
    srv = Server(("0.0.0.0" if ip else "127.0.0.1", a.port), make_handler(api))
    srv.lan_ip, srv.passcode = ip, (lan_passcode(renew=a.new_passcode) if ip else None)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"首頁：{url}　儀表板：{url}app（Ctrl+C 結束）｜報告：{a.llm}")
    if ip:
        print("\n" + "=" * 52)
        print(f"  📱 手機（連同一個 Wi-Fi）打開：http://{ip}:{a.port}/　（首頁；儀表板在 /app）")
        print(f"     通行碼：{srv.passcode}　（設定頁「手機觀看」也看得到；要換一組：bash start_demo.sh --new-passcode）")
        print("  macOS 問「要允許接受連入連線嗎？」→ 選允許")
        print("  連不到：場地 Wi-Fi 可能擋裝置互連 → Mac 改連手機熱點，重開儀表板")
        print("=" * 52 + "\n")
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if det.running():                  # 儀表板正常關掉：把它啟動的偵測也好好停掉（不留在背景佔住 USB 埠）
            print("停止即時偵測…")
            det.stop()


if __name__ == "__main__":
    main()
