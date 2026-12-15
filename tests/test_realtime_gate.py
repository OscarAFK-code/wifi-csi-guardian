"""即時引擎 + 品質閘門 + 展場規則的端到端測試（合成 CSI，不需要板子、真實資料或模型）"""
import numpy as np
import pytest

pytest.importorskip("scipy")
import realtime as rt  # noqa: E402
import synth  # noqa: E402
from quality_gate import QualityGate, load_config  # noqa: E402

FALLS = [72.0, 104.8]          # fall_scenario(2) 的跌倒時間（從檔案開頭算，秒）


def run(d, gate=True):
    g = QualityGate(load_config()) if gate else None
    _, eng = rt.replay(None, rt.BoothRule().as_model(), gate=g, d=d)
    alarms = [c - eng.t_start for c, p, a in eng.cands if a]
    return eng, g, alarms


@pytest.fixture(scope="module")
def clean():
    return synth.make(synth.fall_scenario(2))


def test_booth_detects_synthetic_falls(clean):
    _, _, alarms = run(clean)
    assert len(alarms) == 2
    for f, a in zip(FALLS, alarms):
        assert -1.0 <= a - f <= 2.0


def test_gate_does_not_change_clean_result(clean):
    """乾淨資料：開不開閘門，結果一樣（閘門不能改變初賽的重播結果）"""
    _, _, a1 = run(clean, gate=True)
    _, _, a0 = run(clean, gate=False)
    assert a1 == a0


def test_random_drop_30pct_blocks_alarms(clean):
    """跌倒前後隨機刪 30% 封包 → 那段進入 UNAVAILABLE、0 次警報（而不是亂報）"""
    rng = np.random.default_rng(1)
    t = clean["th"] - clean["th"][0]
    keep = ~((t > 66) & (t < 85) & (rng.random(len(t)) < 0.30))
    eng, g, alarms = run(synth.subset(clean, keep))
    states = {s for (now, s) in g.history if 68 < now - clean["th"][0] < 84}
    assert "UNAVAILABLE" in states
    assert all(not (66 < a < 86) for a in alarms)


def test_cut_5s_is_unavailable(clean):
    """切掉 5 秒（模擬 USB 鬆脫）→ 那段一定是 UNAVAILABLE，且原因是資料中斷"""
    t = clean["th"] - clean["th"][0]
    keep = ~((t > 90) & (t < 95))
    eng, g, _ = run(synth.subset(clean, keep))
    during = [s for (now, s) in g.history if 94 <= now - clean["th"][0] < 95]
    assert during and set(during) == {"UNAVAILABLE"}


def test_gap_inside_one_chunk_still_blocks_alarm(clean):
    """重播時一批封包同時含「斷線前」與「斷線後」：斷線那幾秒也要先評估成 UNAVAILABLE，
    不能讓模型拿內插過的空白（看起來像倒下後不動）先下判斷（12/15 gate_check 在 S03 抓到的重播 bug）"""
    t = clean["th"] - clean["th"][0]
    keep = ~((t > FALLS[0] - 1.0) & (t < FALLS[0] + 4.0))      # 尖峰前的候選，「之後 2.5～7.5 秒」正好落在斷線裡
    _, _, a0 = run(synth.subset(clean, keep), gate=False)
    assert any(FALLS[0] - 8 < a < FALLS[0] for a in a0)           # 不開閘門：會在斷線上亂報（確認這個情境真的會出事）
    _, g, alarms = run(synth.subset(clean, keep))
    assert all(not (FALLS[0] - 8 < a < FALLS[0] + 10) for a in alarms)
    assert any(s == "UNAVAILABLE" for now, s in g.history if 0 < now - clean["th"][0] - FALLS[0] < 4)
