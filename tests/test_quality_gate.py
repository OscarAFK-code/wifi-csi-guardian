"""觀察品質閘門（W2）：用合成的封包流測，不需要板子、資料或模型"""
import numpy as np
import pytest

from quality_gate import DEGRADED, OK, UNAVAILABLE, QualityGate, load_config

FS_PKT = 90.0


def stream(gate, t0, t1, keep=1.0, seed=0, id0=0, step=1.0):
    """t0～t1 秒的封包（90 筆/秒），隨機留下 keep 的比例；每 step 秒 evaluate 一次，回傳狀態序列"""
    rng = np.random.default_rng(seed)
    t = np.arange(t0, t1, 1 / FS_PKT)
    ids = id0 + np.arange(len(t))
    m = rng.random(len(t)) < keep
    t, ids = t[m], ids[m]
    out = []
    for a in np.arange(t0, t1, step):
        k = (t >= a) & (t < a + step)
        gate.add_packets(t[k], ids[k])
        gate.add_mi(np.full(int(step * 10), 1.0))
        out.append(gate.evaluate(a + step).state)
    return out, (ids[-1] + 1 if len(ids) else id0)


@pytest.fixture
def gate():
    g = QualityGate(load_config())
    g.set_calibration(1.0)
    return g


def test_clean_stream_is_ok(gate):
    s, _ = stream(gate, 0, 30)
    assert s[-1] == OK
    assert set(s[5:]) == {OK}


def test_not_calibrated_is_unavailable():
    g = QualityGate(load_config())
    s, _ = stream(g, 0, 10)
    assert s[-1] == UNAVAILABLE and "校正中" in g.shown.reasons


def test_interruption_within_3s(gate):
    """拔掉 USB：最後一筆之後超過 3 秒 → 無法判定：資料中斷（驗收：3 秒內）"""
    stream(gate, 0, 20)
    assert gate.evaluate(20.5).state != UNAVAILABLE     # 斷線 0.5 秒：還不到「中斷」
    q = gate.evaluate(22.9)
    assert q.state == UNAVAILABLE and q.reasons[0].startswith("資料中斷")


def test_drop_30_percent_degrades_or_blocks(gate):
    """隨機刪 30% → 遺失 > 25% → 無法判定"""
    s, _ = stream(gate, 0, 20, keep=0.70)
    assert s[-1] == UNAVAILABLE
    assert any("遺失" in r or "封包太少" in r for r in gate.shown.reasons)


def test_drop_15_percent_is_degraded(gate):
    s, _ = stream(gate, 0, 20, keep=0.85, seed=3)
    assert s[-1] == DEGRADED


def test_noise_floor(gate):
    """環境一直很吵（底噪 4 倍）→ 無法判定；偶爾走動（底噪仍低）→ 正常"""
    stream(gate, 0, 10)
    walk = np.r_[np.full(200, 3.0), np.full(100, 1.0)]   # 20 秒走動、10 秒靜止
    gate.add_mi(walk)
    assert gate.evaluate(10.0).state == OK
    gate.add_mi(np.full(300, 4.0))
    q = gate.evaluate(10.0)
    assert q.state == UNAVAILABLE and "環境太吵" in q.reasons[0]


def test_recovery_needs_stable_period(gate):
    """中斷後恢復：要連續 recover_s 秒正常才回到 OK（燈號不會一直閃）"""
    _, nid = stream(gate, 0, 10)
    assert gate.evaluate(14.0).state == UNAVAILABLE
    s, _ = stream(gate, 14.0, 22.0, id0=nid)
    assert s[0] == UNAVAILABLE           # 剛恢復的第一秒還沒回來
    assert s[-1] == OK


def test_blocked_window(gate):
    stream(gate, 0, 10)
    gate.evaluate(14.0)                   # 中斷
    assert gate.blocked_since(20.0, 12.0)
    assert not gate.blocked_since(40.0, 12.0)


def test_id_reset_not_counted_as_loss(gate):
    """A 重開、流水號從 0 開始：不能算成大量遺失"""
    _, _ = stream(gate, 0, 10, id0=50000)
    s, _ = stream(gate, 10, 20, id0=0)
    assert s[-1] == OK


def test_quality_dict_matches_schema(gate):
    stream(gate, 0, 10)
    d = gate.shown.as_dict()
    assert set(d) == {"pkt_rate", "loss", "noise_ratio", "gap_s", "state"}
    assert d["state"] in (OK, DEGRADED, UNAVAILABLE)
