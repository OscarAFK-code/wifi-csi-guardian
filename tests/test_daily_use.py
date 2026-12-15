"""決賽 W3：日常使用錄製流程與警報合併（不需要板子與資料）"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import record_session as rs  # noqa: E402
from daily_use import merge  # noqa: E402


def test_daily_use_plan_has_no_hard_actions_or_falls():
    plan = rs.build_plan(["P1", "P3"], [], daily_use=2)
    names = [b[0] for b in plan]
    assert names == ["empty_start"] + ["daily_use"] * 4 + ["empty_end"]
    assert [b[1] for b in plan if b[0] == "daily_use"] == ["P1", "P1", "P3", "P3"]
    labels = {st.label for _, _, steps in plan for st in steps}
    assert "fall" not in labels and "lying" not in labels
    round_min = sum(st.sec for st in rs.daily_use_steps()) / 60
    assert 10 <= round_min <= 12


def test_normal_plan_unchanged():
    names = [b[0] for b in rs.build_plan(["P1"], [])]
    assert names == ["empty_start", "daily", "hard", "fall_dry", "fall_shower", "empty_end"]


def test_merge_within_15s():
    assert merge([100.0, 105.0, 114.9, 115.1, 200.0]) == [100.0, 115.1, 200.0]
    assert merge([]) == []
