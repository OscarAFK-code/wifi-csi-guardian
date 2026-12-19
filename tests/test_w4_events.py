"""W4：事件紀錄、每日統計、LLM 報告的檢查與備援、儀表板 API（不需要網路、金鑰、板子）"""
import json
import os
from datetime import date, datetime

import pytest

import daily_report as dr
from daily_stats import TZ, daily_stats, load_rules
from event_store import StateTracker, connect, fetch, insert
from simulate_week import simulate

D = date(2026, 12, 18)


def ts(h, m=0, s=0, d=D):
    return datetime(d.year, d.month, d.day, h, m, s, tzinfo=TZ).timestamp()


@pytest.fixture
def con():
    return connect(":memory:")


@pytest.fixture(scope="module")
def sim():
    c = connect(":memory:")
    simulate(c, D, days=14, seed=7)
    return c


# ---------------- 事件紀錄 ----------------
def test_tracker_debounces_flapping(con):
    """活動／靜止每秒來回跳 → 不產生事件；穩定 3 秒以上才換"""
    tr = StateTracker(con, "live", "test")
    t = ts(8)
    for i in range(10):
        tr.observe(t + i, "active", 0.8, {"state": "OK"})
    for i in range(10, 20):
        tr.observe(t + i, "still" if i % 2 else "active", 0.6, {"state": "OK"})
    for i in range(20, 30):
        tr.observe(t + i, "still", 0.7, {"state": "OK"})
    tr.close(t + 30)
    ev = fetch(con, "live", t - 1, t + 60)
    assert [e["type"] for e in ev] == ["active", "still"]
    assert ev[1]["start_ts"] == pytest.approx(t + 20)        # 回推到第一次看到穩定的「靜止」
    assert ev[0]["end_ts"] == pytest.approx(t + 20)


def test_unavailable_overrides_model(con):
    tr = StateTracker(con, "live", "test")
    t = ts(9)
    for i in range(5):
        tr.observe(t + i, "active", 0.9, {"state": "OK"})
    tr.observe(t + 5, "active", 0.9, {"state": "UNAVAILABLE"})   # 品質不足：立刻記成無法判定
    tr.close(t + 6)
    ev = fetch(con, "live", t - 1, t + 60)
    assert [e["type"] for e in ev] == ["active", "unavailable"]
    assert ev[1]["confidence"] is None


def test_alarm_point_event_and_status_file(con, tmp_path):
    p = tmp_path / "status.json"
    tr = StateTracker(con, "replay", "test", status_path=str(p))
    tr.observe(ts(10), "still", 0.7, {"state": "OK"})
    tr.alarm(ts(10, 0, 5), 0.69, notified=False)
    ev = [e for e in fetch(con, "replay", ts(9), ts(11)) if e["type"] == "fall_alert"]
    assert len(ev) == 1 and ev[0]["start_ts"] == ev[0]["end_ts"] and ev[0]["review_status"] == "pending"
    st = json.loads(p.read_text(encoding="utf-8"))
    assert st["zh"] == "靜止" and st["last_alarm_ts"] == pytest.approx(ts(10, 0, 5))


# ---------------- 每日統計 ----------------
def test_visits_merge_short_gaps_and_night(con):
    r = load_rules(None)
    ev = [("active", ts(2, 30), ts(2, 33)), ("empty", ts(2, 33), ts(2, 33, 30)), ("still", ts(2, 33, 30), ts(2, 36)),
          ("active", ts(8), ts(8, 0, 10)),                     # 10 秒：太短，不算一次
          ("still", ts(14), ts(14, 20)), ("unavailable", ts(15), ts(15, 40))]
    for typ, a, b in ev:
        insert(con, {"type": typ, "start_ts": a, "end_ts": b, "source": "live"})
    s = daily_stats(con, D, "live", r)
    assert s["visits"] == 2                                   # 2:30 那次中間無人 30 秒 → 合併
    assert s["night_visits"] == 1
    assert s["longest_minutes"] == 20.0 and s["longest_start"] == "14:00"
    assert s["unavailable_minutes"] == 40.0
    assert s["baseline"] is None and s["flags"] == [i for i in s["flags"] if i["rule"] == "unavailable"]


def test_sim_week_flags_last_day(sim):
    s = daily_stats(sim, D, "simulated")
    rules = {f["rule"] for f in s["flags"]}
    assert {"long_stay", "night_more"} <= rules
    normal = daily_stats(sim, date(2026, 12, 12), "simulated")
    assert normal["flags"] == []
    alert_day = daily_stats(sim, date(2026, 12, 16), "simulated")
    assert alert_day["fall_alerts"] == 1 and alert_day["fall_alerts_false"] == 1


# ---------------- 報告：數字檢查、禁字、備援 ----------------
def test_numbers_in_text_chinese_and_times():
    assert sorted(dr.numbers_in_text("昨晚兩次、15:42 開始、十二分鐘")) == [2.0, 12.0, 15.0, 42.0]


def test_validate_rejects_invented_numbers_and_banned_words(sim):
    s = daily_stats(sim, D, "simulated")
    good = dr.template(s)
    assert not [p for p in dr.validate(good, s) if "數字" in p or "字眼" in p]
    bad = good + "約為平常的 2.5 倍。"
    assert any("沒有的數字" in p for p in dr.validate(bad, s))
    assert any("字眼" in p for p in dr.validate(good + "可能有頻尿。", s))


def _fake(text):
    return lambda system, user: (text, "fake-model")


def test_generate_falls_back_on_bad_llm(sim):
    s = daily_stats(sim, D, "simulated")
    r = dr.generate(s, _fake("今天進出 99 次，建議就醫。"))
    assert r["method"] == "template" and r["problems"]
    assert r["text"].startswith("【模擬資料】") and r["text"].endswith(dr.ENDING)


def test_generate_accepts_faithful_llm(sim):
    s = daily_stats(sim, D, "simulated")
    b = s["baseline"]
    body = (f"今天長輩進出浴室 {s['visits']} 次，合計約 {s['total_minutes']:g} 分鐘，平均每次 {s['avg_minutes']:g} 分鐘。"
            f"最長的一次在 {s['longest_start']} 開始，停留了 {s['longest_minutes']:g} 分鐘，比平常最長約 {b['longest_minutes']:g} 分鐘來得久。"
            f"夜間（{s['night_window']}）進出 {s['night_visits']} 次，平常大約 {b['night_visits']:g} 次；"
            f"整天的進出次數也比平常約 {b['visits']:g} 次多一些。這幾項和平常不太一樣，"
            "建議找個時間打電話關心一下，或直接問問長輩今天過得如何，也可以留意接下來幾天是否持續。")
    r = dr.generate(s, _fake(body))
    assert r["problems"] == [] and r["method"] == "llm" and r["model"] == "fake-model"


def test_generate_retries_once_with_feedback(sim):
    """第一版沒過檢查 → 把問題回饋給模型重寫一次；第二版通過就用 LLM 的版本"""
    s = daily_stats(sim, D, "simulated")
    good, calls = dr.template(s), []

    def llm(system, user):
        calls.append(user)
        return ("今天進出 99 次。" if len(calls) == 1 else good), "fake-model"
    r = dr.generate(s, llm)
    assert len(calls) == 2 and "上一版沒有通過檢查" in calls[1] and "99" in calls[1]
    assert r["method"] == "llm" and r["problems"] == []


def test_demo_key_uses_claude_code(tmp_path, monkeypatch):
    """展示用金鑰（sk-ant-demo-）：不打 API，改叫本機 claude -p；不給工具、拿掉 ANTHROPIC_API_KEY"""
    import json as _j
    import subprocess
    import llm_settings as L
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(cmd=cmd, env=kw["env"], input=kw["input"])
        out = {"result": "連線成功", "is_error": False,
               "modelUsage": {"claude-haiku": {"outputTokens": 3}, "claude-opus": {"outputTokens": 9}}}
        return subprocess.CompletedProcess(cmd, 0, _j.dumps(out), "")
    monkeypatch.setattr(L.subprocess, "run", fake_run)
    monkeypatch.setattr(L, "_claude_bin", lambda: "/bin/claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "real-key-should-not-pass")
    cfg = L.save({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": L.DEMO_PREFIX + "abcd1234"},
                 str(tmp_path / "llm.local.json"))
    text, model = L.make_llm(cfg)("sys", "測試")
    assert text == "連線成功" and model == "claude-opus"
    assert seen["cmd"][:4] == ["/bin/claude", "-p", "--model", "opus"] and "--tools" in seen["cmd"]
    assert "ANTHROPIC_API_KEY" not in seen["env"] and seen["input"] == "測試"
    assert L.public(cfg)["key_tail"] == "1234"


def test_generate_survives_llm_exception(sim):
    def boom(system, user):
        raise ConnectionError("no network")
    r = dr.generate(daily_stats(sim, D, "simulated"), boom)
    assert r["method"] == "template" and "LLM 失敗" in r["problems"][0]


def test_no_llm_needed_offline(sim):
    r = dr.generate(daily_stats(sim, D, "simulated"), dr.get_llm("none"))
    assert r["method"] == "template" and dr.ENDING in r["text"]


# ---------------- 儀表板 API ----------------
def test_dashboard_api(tmp_path):
    from dashboard import API
    db = str(tmp_path / "e.db")
    simulate(connect(db), D, days=10, seed=1)
    api = API(db, "none", status_path=str(tmp_path / "none.json"))
    assert api.days({"source": "simulated"})["dates"][-1] == D.isoformat()
    day = api.day({"source": "simulated"})
    assert day["stats"]["date"] == D.isoformat() and day["events"]
    assert len(api.week({"source": "simulated"})["days"]) == 7
    rep = api.report({"source": "simulated"})
    assert rep["method"] == "template" and rep["text"].endswith(dr.ENDING)
    assert api.report({"source": "simulated"})["cached"] is True
    assert api.status({}) == {"running": False}
    al = api.alerts({"source": "simulated"})["alerts"]
    assert al and api.review({"id": al[0]["id"], "status": "confirmed"})["updated"] == 1
    with pytest.raises(ValueError):
        api.review({"id": al[0]["id"], "status": "hack"})


def test_validate_rejects_chinese_numerals():
    stats = {"date": "2026-12-18", "visits": 12, "flags": []}
    assert any("中文數字" in p for p in dr.validate("今天進出浴室十二回，平常約七成。", stats))
    assert any("中文數字" in p for p in dr.validate("停留了半小時。", stats))
    assert dr.stray_zh_numerals("半夜進出 3 次，最長一次 40 分鐘，建議打電話關心一下。") == []
    assert dr.stray_zh_numerals("夜間進出一次。") == ["一"]          # 當數量用的「一次」仍然擋


def test_dashboard_http_rejects_foreign_host_and_origin(tmp_path):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from dashboard import API, make_handler
    con = connect(str(tmp_path / "e.db"))
    simulate(con, date(2026, 12, 18), days=3)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(API(str(tmp_path / "e.db"), "none", str(tmp_path / "s.json"))))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def code(path, method="GET", headers=None, body=None):
        req = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
        try:
            return urllib.request.urlopen(req, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code
    try:
        assert code("/api/days?source=simulated") == 200
        assert code("/api/days?source=simulated", headers={"Host": "evil.example:80"}) == 403
        body = json.dumps({"id": "x", "status": "confirmed"}).encode()
        assert code("/api/review", "POST", {"Content-Type": "application/json"}, body) == 403          # 沒有 Origin
        assert code("/api/review", "POST", {"Origin": "http://evil.example", "Content-Type": "application/json"}, body) == 403
        assert code("/api/review", "POST", {"Origin": base, "Content-Type": "text/plain"}, body) == 415
        assert code("/api/review", "POST", {"Origin": base, "Content-Type": "application/json"}, body) == 200
    finally:
        srv.shutdown()



def test_dashboard_serves_react_build_and_blocks_paths(tmp_path):
    """網頁是 React，打包好的檔案（app/web/）有 commit；/assets/ 只送那個資料夾裡的檔案"""
    import os
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    import dashboard
    from dashboard import API, make_handler
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(API(str(tmp_path / "e.db"), "none", str(tmp_path / "s.json"))))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(path):
        try:
            r = urllib.request.urlopen(base + path, timeout=5)
            return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, "", b""
    try:
        for page in ("/", "/app"):
            st, ct, body = get(page)
            assert st == 200 and ct.startswith("text/html") and b'id="root"' in body
        assets = os.listdir(os.path.join(dashboard.WEB, "assets"))
        js = next(a for a in assets if a.endswith(".js"))
        st, ct, _ = get("/assets/" + js)
        assert st == 200 and ct.startswith("text/javascript")
        for bad in ("/assets/../dashboard.py", "/assets/..%2Fapp.html", "/assets/%2e%2e/app.html", "/assets/nope.js", "/assets/x.py"):
            assert get(bad)[0] == 404, bad
    finally:
        srv.shutdown()


# ---------------- 儀表板 LLM 設定（決賽 v2） ----------------
def test_llm_settings_save_mask_and_ban(tmp_path):
    import llm_settings as ls
    p = str(tmp_path / "llm.local.json")
    with pytest.raises(ValueError):
        ls.save({"provider": "openai", "model": "deepseek-chat", "api_key": "k" * 20}, p)   # 競賽禁止的模型
    with pytest.raises(ValueError):
        ls.save({"provider": "deepseek", "model": "x", "api_key": "k" * 20}, p)             # 不在清單的供應商
    with pytest.raises(ValueError):
        ls.save({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": ""}, p)     # 要金鑰
    ls.save({"provider": "anthropic", "model": "", "api_key": "sk-test-0123456789abcd"}, p)
    pub = ls.public(ls.load(p))
    assert pub["model"] == "claude-opus-5-5" and pub["has_key"] and pub["key_tail"] == "abcd"
    assert "sk-test" not in json.dumps(pub)                                                 # 網頁拿不到整把金鑰
    ls.save({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": ""}, p)        # 留白＝沿用
    assert ls.load(p)["api_key"] == "sk-test-0123456789abcd"
    assert oct(os.stat(p).st_mode & 0o777) == "0o600"


def test_dashboard_report_uses_configured_llm(tmp_path, monkeypatch):
    import llm_settings as ls
    from dashboard import API
    db = str(tmp_path / "e.db")
    simulate(connect(db), D, days=10, seed=1)
    sp = str(tmp_path / "llm.local.json")
    ls.save({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": "sk-test-0123456789abcd"}, sp)
    s = daily_stats(connect(db), D, "simulated")
    body = dr.template(s)                    # 用範本當「LLM 的輸出」：數字一定都對得上
    calls = []
    monkeypatch.setattr(ls, "make_llm", lambda cfg: (lambda sy, us: (calls.append(1), (body, "fake-model"))[1]))
    api = API(db, "auto", status_path=str(tmp_path / "s.json"), settings_path=sp)
    rep = api.report({"source": "simulated"})
    assert rep["method"] == "llm" and rep["body"] == body and rep["by"] == "Anthropic Claude" and rep["llm_ready"]
    assert api.report({"source": "simulated"})["cached"] is True and len(calls) == 1


def _flaky_api(tmp_path, monkeypatch, end):
    """設定好 LLM，但前幾次呼叫會失敗（模擬展場斷網）；回傳 (api, state)"""
    import llm_settings as ls
    from dashboard import API
    db = str(tmp_path / "e.db")
    simulate(connect(db), end, days=10, seed=1)
    sp = str(tmp_path / "llm.local.json")
    ls.save({"provider": "anthropic", "model": "claude-opus-5-5", "api_key": "sk-test-0123456789abcd"}, sp)
    body = dr.template(daily_stats(connect(db), end, "simulated"))
    state = {"down": True, "calls": 0}

    def llm(sy, us):
        state["calls"] += 1
        if state["down"]:
            raise OSError("network unreachable")
        return body, "fake-model"
    monkeypatch.setattr(ls, "make_llm", lambda cfg: llm)
    return API(db, "auto", status_path=str(tmp_path / "s.json"), settings_path=sp), state


def test_report_llm_failure_not_cached_past_day(tmp_path, monkeypatch):
    """過去的日期：LLM 連不上的結果不能存進資料庫，否則那天永遠只有範本（12/16 審查發現）"""
    import dashboard
    api, state = _flaky_api(tmp_path, monkeypatch, D)
    q = {"source": "simulated", "date": D.isoformat()}
    r = api.report(q)
    assert r["method"] == "template" and dr.llm_failed(r) and state["calls"] == 1
    assert api.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0
    # 等待期間：不再打 LLM（斷網時不要每頁卡住），網頁仍顯示「暫時連不上」，也不存
    r = api.report(q)
    assert state["calls"] == 1 and dr.llm_failed(r)
    assert api.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0
    # 等待時間過了、網路恢復 → 自動重試成功並快取
    state["down"] = False
    api._fail_at -= dashboard.RETRY_SEC + 1
    r = api.report(q)
    assert r["method"] == "llm" and state["calls"] == 2
    assert api.report(q)["cached"] is True and state["calls"] == 2


def test_report_old_cached_failure_is_retried(tmp_path, monkeypatch):
    """舊版存進資料庫的失敗結果：當作沒有快取，重新產生"""
    api, state = _flaky_api(tmp_path, monkeypatch, D)
    st = daily_stats(api.con, D, "simulated")
    rep = dr.generate(st, None)
    api.con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                    (D.isoformat(), "simulated", rep["text"], "template", None,
                     json.dumps(["LLM 失敗：OSError: x"], ensure_ascii=False), 0.0))
    api.con.commit()
    state["down"] = False
    r = api.report({"source": "simulated", "date": D.isoformat()})
    assert r["method"] == "llm" and state["calls"] == 1


def test_report_llm_failure_not_remembered_today(tmp_path, monkeypatch):
    """今天：連不上的結果不能記住（統計沒變就會一直顯示範本）；等待時間過了要重試"""
    import dashboard
    today = datetime.now(TZ).date()
    api, state = _flaky_api(tmp_path, monkeypatch, today)
    q = {"source": "simulated", "date": today.isoformat()}
    assert dr.llm_failed(api.report(q)) and state["calls"] == 1
    assert dr.llm_failed(api.report(q)) and state["calls"] == 1      # 等待中
    state["down"] = False
    api._fail_at -= dashboard.RETRY_SEC + 1
    r = api.report(q)
    assert r["method"] == "llm" and state["calls"] == 2
    assert api.report(q)["method"] == "llm" and state["calls"] == 2  # 統計沒變：用記住的成功版本


def test_all_view_merges_sources(sim):
    """儀表板「全部紀錄」：同一天的重播事件和模擬歷史放在同一條時間軸；報告依當天實際來源加標示"""
    from event_store import ALL
    from daily_stats import available_dates
    st = daily_stats(sim, D, ALL)
    assert st["sources"] == ["simulated"] and dr.source_label(st) == "【模擬資料】"
    assert available_dates(sim, ALL) == available_dates(sim, "simulated")
