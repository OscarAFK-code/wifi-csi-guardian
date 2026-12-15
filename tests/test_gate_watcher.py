"""系統通知時機：開機校正不通知；監測中斷線 → 斷線 + 重新校正期間累計 10 秒就通知；恢復後再通知一次"""
import realtime as rt
from quality_gate import UNAVAILABLE


class Q:
    def __init__(self, state):
        self.state = state

    def text(self):
        return self.state


class Gate:
    def __init__(self):
        self.state = UNAVAILABLE

    def evaluate(self, now, calibrated):
        return Q(self.state)


class Clock:
    t = 0.0

    def clock(self):
        return self.t


class Eng:
    def __init__(self):
        self.gate, self.cal = Gate(), None


class Alerts:
    def __init__(self):
        self.msgs = []

    def system(self, m):
        self.msgs.append((Clock.t, m))


def run(eng, w, t0, t1, rdr):
    for t in range(t0, t1):
        rdr.t = Clock.t = float(t)
        w.tick()


def test_notify_timing_across_recalibration():
    eng, rdr, al = Eng(), Clock(), Alerts()
    w = rt.GateWatcher(eng, rdr, al)
    run(eng, w, 0, 30, rdr)                     # 開機校正 30 秒：不通知
    assert al.msgs == []
    eng.cal, eng.gate.state = 1.0, "OK"
    run(eng, w, 30, 40, rdr)
    eng.gate.state = UNAVAILABLE                # t=40 拔線
    run(eng, w, 40, 44, rdr)
    eng.cal = None                              # t=44 插回、B 重開 → 重新校正
    run(eng, w, 44, 70, rdr)
    assert len(al.msgs) == 1 and 50 <= al.msgs[0][0] <= 52      # 斷線後約 10 秒就通知（不是等校正完）
    eng.cal, eng.gate.state = 1.0, "OK"
    run(eng, w, 70, 75, rdr)
    assert len(al.msgs) == 2 and "恢復" in al.msgs[1][1]
