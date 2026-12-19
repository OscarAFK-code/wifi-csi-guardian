"""儀表板「即時偵測」頁（12/16）：realtime.py 寫的即時畫面、儀表板啟動／停止偵測（合成資料，不需要板子或模型）"""
import json
import os
import sys
import time

import numpy as np
import pytest

pytest.importorskip("scipy")
import realtime as rt  # noqa: E402
import synth  # noqa: E402
from detector import Detector  # noqa: E402


class _Reader:
    n_ok = 900


class _Alerts:
    def __init__(self, wall=None):
        self.last_wall, self.last_text = wall, "12:00:00 偵測到跌倒（信心 100%）"


@pytest.fixture(scope="module")
def eng():
    _, e = rt.replay(None, rt.BoothRule().as_model(), d=synth.make(synth.fall_scenario(2)))
    return e


def test_live_frame_shapes_and_values(eng):
    fr = rt.live_frame(eng, _Alerts(), _Reader(), None, "booth", time.time() - 10)
    assert fr["phase"] == "ok" and fr["headline"] == "監測中"
    assert len(fr["heat"]) == rt.HEAT_ROWS and all(len(r) == rt.HEAT_COLS for r in fr["heat"])
    assert max(max(r) for r in fr["heat"]) <= 25 and min(min(r) for r in fr["heat"]) >= -25
    ts = [t for t, _ in fr["mi"]]
    assert ts == sorted(ts) and -rt.LIVE_SPAN <= ts[0] and ts[-1] <= 0.01
    assert all(-rt.LIVE_SPAN <= c[0] <= 0 and isinstance(c[3], bool) for c in fr["cands"])
    assert fr["n_alarms"] == 2 and fr["state"] is None          # 展場模式沒有活動狀態
    json.dumps(fr)                                               # 一定能存成 JSON（沒有 numpy 型別、NaN）


def test_live_frame_alarm_and_calibrating(eng):
    assert rt.live_frame(eng, _Alerts(time.time()), _Reader(), None, "booth", 0)["phase"] == "alarm"
    assert rt.live_frame(eng, _Alerts(time.time() - 60), _Reader(), None, "booth", 0)["phase"] == "ok"
    e2 = rt.Engine(rt.BoothRule().as_model(), log=lambda *a: None)
    assert rt.live_frame(e2, None, _Reader(), None, "booth", 0)["phase"] == "waiting"
    d = synth.make([(10, 0.0, "empty")])
    e2.feed(d["lts"], d["agc"], d["fft"], d["raw"])
    fr = rt.live_frame(e2, None, _Reader(), None, "booth", 0)
    assert fr["phase"] == "calibrating" and 0 < fr["cal_left"] <= e2.cal_sec


def test_live_writer_atomic_rate_limited_and_never_raises(eng, tmp_path):
    p = str(tmp_path / "f.json")
    w = rt.LiveWriter(p, every=10)
    w(eng, None, _Reader(), None, "booth", 0)
    t1 = os.path.getmtime(p)
    assert json.load(open(p, encoding="utf-8"))["phase"] == "ok" and not os.path.exists(p + ".tmp")
    w(eng, None, _Reader(), None, "booth", 0)                    # 10 秒內不重寫
    assert os.path.getmtime(p) == t1
    bad = rt.LiveWriter(str(tmp_path / "x.json"))
    bad.path = str(tmp_path / "no" / "such" / "dir" / "x.json")
    bad(eng, None, _Reader(), None, "booth", 0)                  # 寫不進去：只印警告，不能讓偵測停下來
    assert bad.warned


# ---------------- 儀表板啟動／停止 ----------------
FAKE = """import json, os, signal, sys, time
a = sys.argv
p = a[a.index("--live-json") + 1]
def bye(*_):
    print("收到停止", flush=True); sys.exit(0)
signal.signal(signal.SIGINT, bye)
print("args " + " ".join(a[1:]), flush=True)
while True:
    json.dump({"ts": time.time(), "phase": "ok", "headline": "監測中"}, open(p + ".tmp", "w")); os.replace(p + ".tmp", p)
    time.sleep(0.2)
"""


@pytest.fixture()
def det(tmp_path):
    script = tmp_path / "realtime.py"                # 名字要有 realtime.py（接手時用來確認 pid 是偵測程式）
    script.write_text(FAKE, encoding="utf-8")
    raw = tmp_path / "raw" / "s1"
    raw.mkdir(parents=True)
    (raw / "csi.csv").write_text("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n", encoding="utf-8")
    d = Detector(live_path=str(tmp_path / "live.json"), python=sys.executable, script=str(script),
                 raw_dir=str(tmp_path / "raw"), model=str(tmp_path / "none.joblib"),
                 log_dir=str(tmp_path / "logs"), pid_path=str(tmp_path / "detect.pid"))
    yield d
    d.stop(wait=1)


def _wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_detector_start_live_stop(det, tmp_path):
    st = det.start({"mode": "replay", "file": os.path.join("s1", "csi.csv"), "from_sec": 5})
    assert st["running"] and st["opts"]["rule"] == "booth"      # 沒有模型 → 自動用展場規則
    assert _wait(lambda: det.live().get("fresh"))
    assert det.live()["headline"] == "監測中"
    assert any("--simulate" in ln and "--mode booth" in ln for ln in det.status()["log"])
    with pytest.raises(ValueError):
        det.start({"mode": "booth"})                             # 不能開第二個
    assert os.path.exists(tmp_path / "detect.pid")
    st = det.stop()
    assert not st["running"] and not det.live()["fresh"]
    assert not os.path.exists(tmp_path / "detect.pid")
    assert any("收到停止" in ln for ln in st["log"])            # 用 SIGINT 好好停（realtime.py 會收尾事件紀錄）


def test_detector_rejects_bad_options(det):
    for body in ({"mode": "rm -rf"}, {"mode": "replay", "file": "../../etc/passwd"},
                 {"mode": "replay", "file": "/etc/passwd"}, {"mode": "booth", "calib_sec": 5},
                 {"mode": "replay", "file": os.path.join("s1", "csi.csv"), "speed": 100},
                 {"mode": "bathroom"}):                          # 沒有模型時不能開浴室模式
        with pytest.raises(ValueError):
            det.command(body)
    cmd, _ = det.command({"mode": "booth"})
    assert cmd[cmd.index("--calib-sec") + 1] == "25" and "--no-gui" in cmd


def test_detector_refuses_when_another_detector_is_writing(det):
    with open(det.live_path, "w") as f:
        json.dump({"ts": time.time()}, f)
    assert det.status()["external"]
    with pytest.raises(ValueError, match="另一個偵測程式"):
        det.start({"mode": "booth"})


def test_detector_adopts_after_dashboard_restart(det):
    det.start({"mode": "booth"})
    d2 = Detector(live_path=det.live_path, python=det.python, script=det.script, raw_dir=det.raw_dir,
                  model=det.model, log_dir=det.log_dir, pid_path=det.pid_path)
    assert d2.running() and d2.opts["mode"] == "adopted"
    d2.stop(wait=2)
    assert _wait(lambda: not det.running())


def test_dashboard_detect_endpoints_need_same_origin(tmp_path):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from dashboard import API, make_handler
    d = Detector(live_path=str(tmp_path / "live.json"), raw_dir=str(tmp_path), log_dir=str(tmp_path),
                 pid_path=str(tmp_path / "pid"), model=str(tmp_path / "none"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(API(str(tmp_path / "e.db"), "none", detector=d)))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def call(path, origin=None, body=None):
            h = {"Content-Type": "application/json"}
            if origin:
                h["Origin"] = origin
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode(), h)
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        code, st = call("/api/detect")
        assert code == 200 and st["running"] is False and "booth" in st["modes"]
        assert call("/api/live") == (200, {"fresh": False})
        assert call("/api/detect/start", "http://evil.example", {"mode": "booth"})[0] == 403   # 別的網站不能叫它啟動
        assert call("/api/detect/start", None, {"mode": "booth"})[0] == 403
        assert call("/api/detect/start", f"http://127.0.0.1:{port}", {"mode": "nope"})[0] == 400
    finally:
        srv.shutdown()


def test_realtime_cli_has_live_json_flag():
    src = open(rt.__file__, encoding="utf-8").read()
    assert '"--live-json"' in src and np.isfinite(rt.LIVE_SPAN)


def test_demo_replay_dir(tmp_path):
    """data/replay/（進 git 的展示用重播檔）排在最前面，決賽影片那次第一個；指令指到 data/replay/ 的檔案"""
    import gzip

    from detector import DEFAULT_REPLAY, DEMO_PREFIX
    demo = tmp_path / "replay"
    demo.mkdir()
    for name in ("a_other.csv.gz", DEFAULT_REPLAY[len(DEMO_PREFIX):]):
        with gzip.open(demo / name, "wt") as f:
            f.write("x")
    raw = tmp_path / "raw" / "s1"
    raw.mkdir(parents=True)
    (raw / "csi.csv").write_text("t_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n", encoding="utf-8")
    d = Detector(live_path=str(tmp_path / "live.json"), raw_dir=str(tmp_path / "raw"), demo_dir=str(demo),
                 log_dir=str(tmp_path), pid_path=str(tmp_path / "pid"), model=str(tmp_path / "m.joblib"))
    files = d.replay_files()
    assert files == [DEFAULT_REPLAY, DEMO_PREFIX + "a_other.csv.gz", os.path.join("s1", "csi.csv")]
    cmd, opts = d.command({"mode": "replay", "file": DEFAULT_REPLAY})
    assert cmd[cmd.index("--simulate") + 1] == str(demo / DEFAULT_REPLAY[len(DEMO_PREFIX):])
    with pytest.raises(ValueError):
        d.command({"mode": "replay", "file": DEMO_PREFIX + "../raw/s1/csi.csv"})


def test_load_csv_gz(tmp_path):
    """重播檔可以是 .csv.gz，讀出來和 .csv 一樣"""
    import gzip

    from prep import load_csv
    row = "1.0,100,1,-50,40,-30,None," + " ".join(["1"] * 256) + "\n"
    text = "# name=t\nt_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n" + row + row.replace("1.0,100,1", "1.01,200,2")
    (tmp_path / "a.csv").write_text(text, encoding="utf-8")
    with gzip.open(tmp_path / "a.csv.gz", "wt", encoding="utf-8") as f:
        f.write(text)
    a, b = load_csv(str(tmp_path / "a.csv")), load_csv(str(tmp_path / "a.csv.gz"))
    assert (a["raw"] == b["raw"]).all() and list(b["ids"]) == [1, 2]


def test_replay_files_skip_label_csv(tmp_path):
    """重播清單只列 CSI 訊號檔；labels.csv 之類的標籤檔不列（選了會讓偵測程式當掉）"""
    import detector as D
    raw = tmp_path / "raw" / "table" / "T01"
    raw.mkdir(parents=True)
    (raw / "csi.csv").write_text("# 註解\nt_host,local_ts,id,rssi,agc_gain,fft_gain,comp_gain,raw\n")
    (raw / "labels.csv").write_text("t_start,t_end,label\n")
    (raw / "labels_aligned.csv").write_text("t_start,t_end,label,aligned\n")
    det = D.Detector(live_path=str(tmp_path / "live.json"), raw_dir=str(tmp_path / "raw"),
                     pid_path=str(tmp_path / "pid"), log_dir=str(tmp_path / "logs"), demo_dir=str(tmp_path / "none"))
    assert det.replay_files() == [os.path.join("table", "T01", "csi.csv")]


def test_lan_mode_passcode(tmp_path):
    """--lan：手機（其他裝置）要先輸入通行碼拿到 cookie；這台 Mac 自己不用；Host／Origin 檢查照舊"""
    import http.client
    import threading
    from http.server import ThreadingHTTPServer

    from dashboard import API, LAN_COOKIE, lan_ip, make_handler
    ip = lan_ip()
    if not ip:
        pytest.skip("沒有區網 IP")
    d = Detector(live_path=str(tmp_path / "live.json"), raw_dir=str(tmp_path), log_dir=str(tmp_path),
                 pid_path=str(tmp_path / "pid"), model=str(tmp_path / "none"))
    srv = ThreadingHTTPServer(("0.0.0.0", 0), make_handler(API(str(tmp_path / "e.db"), "none", detector=d)))
    srv.lan_ip, srv.passcode = ip, "abc234"
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def req(host, path, method="GET", headers=None, body=None):
        c = http.client.HTTPConnection(host, port, timeout=5)
        c.request(method, path, body=body, headers={"Host": f"{host}:{port}", **(headers or {})})
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
    try:
        st, _, body = req(ip, "/app")                       # 手機：還沒輸入 → 通行碼頁
        assert st == 200 and "通行碼" in body
        assert req(ip, "/api/settings")[0] == 401
        assert req(ip, "/login?k=wrong1")[0] == 401
        st, h, _ = req(ip, "/login?k=ABC234")              # 大小寫都可以
        assert st == 303 and h["Location"] == "/app"
        cookie = h["Set-Cookie"].split(";")[0]
        assert cookie == f"{LAN_COOKIE}=abc234" and "HttpOnly" in h["Set-Cookie"]
        assert req(ip, "/api/settings", headers={"Cookie": cookie})[0] == 200
        js = {"Cookie": cookie, "Origin": f"http://{ip}:{port}", "Content-Type": "application/json"}
        assert req(ip, "/api/detect/stop", "POST", js, "{}")[0] == 200
        assert req(ip, "/api/detect/stop", "POST", {**js, "Origin": "http://evil.example"}, "{}")[0] == 403
        assert req(ip, "/api/detect/stop", "POST", {**js, "Cookie": ""}, "{}")[0] == 401
        st, h, body = req(ip, "/")                          # 從首頁進來：輸入通行碼後回首頁
        assert st == 200 and 'name="next" value="/"' in body
        st, h, _ = req(ip, "/login?next=/&k=abc234")
        assert st == 303 and h["Location"] == "/"
        assert req(ip, "/login?next=https://evil.example&k=abc234")[1]["Location"] == "/app"   # 不能被拿去轉址到外站
        assert req(ip, "/", headers={"Cookie": cookie})[0] == 200
        lan = json.loads(req("127.0.0.1", "/api/lan")[2])   # 設定頁的手機網址／通行碼：只給這台 Mac
        assert lan == {"enabled": True, "url": f"http://{ip}:{port}/", "passcode": "abc234"}
        assert json.loads(req(ip, "/api/lan", headers={"Cookie": cookie})[2])["passcode"] == "abc234"   # 登入的手機也看得到
        assert req(ip, "/api/lan")[0] == 401                                                       # 沒登入看不到
        assert req("127.0.0.1", "/api/settings")[0] == 200   # 這台 Mac 自己不用通行碼
        assert req(ip, "/api/settings", headers={"Host": f"evil.example:{port}", "Cookie": cookie})[0] == 403
    finally:
        srv.shutdown()


def test_lan_passcode_persists(tmp_path):
    """通行碼存在本機設定檔：重開沿用；renew 才換；檔案權限只給自己"""
    from dashboard import lan_passcode
    p = str(tmp_path / "lan.local.json")
    a = lan_passcode(p)
    assert len(a) == 6 and lan_passcode(p) == a
    assert lan_passcode(p, renew=True) != a           # 換一組（31^6 種，重複機率可忽略）
    assert oct(os.stat(p).st_mode & 0o777) == "0o600"
