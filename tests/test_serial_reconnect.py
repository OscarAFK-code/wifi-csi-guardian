"""USB 拔掉再插回：讀取執行緒要自己重新連上、繼續收資料（12/15 實機拔線測試發現原本不會恢復）"""
import queue
import time

import pytest

serial = pytest.importorskip("serial")
import realtime as rt  # noqa: E402

LINE = ("CSI_DATA,{id},1a:00:00:00:00:00,-50,11,1,0,1,0,1,0,0,0,0,-95,0,11,2,{ts},0,64,0,49,-30,256,0,"
        "\"[" + ",".join(["1"] * 256) + "]\"\n")


class FakePort:
    opened = 0
    plugged = True

    def __init__(self, *a, **k):
        if not FakePort.plugged:
            raise serial.SerialException("could not open port")
        FakePort.opened += 1
        self.n = 0
        self.gen = FakePort.opened

    def readline(self):
        if not FakePort.plugged or (self.gen == 1 and self.n >= 20):
            FakePort.plugged = False                  # 第一條連線送 20 行後「被拔掉」
            raise serial.SerialException("read failed: [Errno 6] Device not configured")
        self.n += 1
        time.sleep(0.001)
        return LINE.format(id=self.n, ts=self.n * 11000).encode()

    def close(self):
        pass


def test_reader_reconnects_after_unplug(tmp_path, monkeypatch):
    monkeypatch.setattr(serial, "Serial", FakePort)
    FakePort.opened, FakePort.plugged = 0, True
    q = queue.Queue()
    r = rt.SerialReader("/dev/fake", 1500000, q, str(tmp_path / "x.csv"))
    r.start()
    time.sleep(0.3)
    assert r.n_ok == 20 and not FakePort.plugged     # 拔掉了，但執行緒還活著在等
    assert r.is_alive()
    FakePort.plugged = True                           # 插回去
    t0 = time.time()
    while r.n_ok <= 20 and time.time() - t0 < 3:
        time.sleep(0.05)
    r.alive = False
    r.join(3)
    assert r.n_reconnect == 1 and r.n_ok > 20
