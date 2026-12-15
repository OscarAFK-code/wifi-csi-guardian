"""W5：docs/architecture/event_schema.json 必須和程式實際寫進 data/events.db 的格式一致
（不需要板子；用 :memory: 資料庫跑 StateTracker）。不依賴 jsonschema 套件，只用到 schema 裡出現的關鍵字。"""
import json
import os
import re

import numpy as np

import event_store as es
from quality_gate import DEGRADED, OK, UNAVAILABLE, Quality

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = json.load(open(os.path.join(ROOT, "docs", "architecture", "event_schema.json"), encoding="utf-8"))
JTYPE = {"string": str, "number": (int, float), "object": dict, "null": type(None), "integer": int}


def check(value, sch, path="$"):
    errs = []
    if "enum" in sch and value not in sch["enum"]:
        errs.append(f"{path}: {value!r} 不在 {sch['enum']}")
    if "type" in sch:
        types = sch["type"] if isinstance(sch["type"], list) else [sch["type"]]
        if not any(isinstance(value, JTYPE[t]) and not (t == "number" and isinstance(value, bool)) for t in types):
            return errs + [f"{path}: 型別 {type(value).__name__} 不是 {types}"]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not np.isfinite(value):
            errs.append(f"{path}: 不是有限數字 {value}")
        if "minimum" in sch and value < sch["minimum"]:
            errs.append(f"{path}: {value} < {sch['minimum']}")
        if "maximum" in sch and value > sch["maximum"]:
            errs.append(f"{path}: {value} > {sch['maximum']}")
    if isinstance(value, str):
        if len(value) < sch.get("minLength", 0):
            errs.append(f"{path}: 空字串")
        if "pattern" in sch and not re.match(sch["pattern"], value):
            errs.append(f"{path}: {value!r} 不符合格式")
    if isinstance(value, dict):
        props = sch.get("properties", {})
        errs += [f"{path}: 少了 {k}" for k in sch.get("required", []) if k not in value]
        if sch.get("additionalProperties") is False:
            errs += [f"{path}: 多了 {k}" for k in value if k not in props]
        for k, v in value.items():
            if k in props:
                errs += check(v, props[k], f"{path}.{k}")
    return errs


def q(state, nr=1.2):
    return Quality(state, [], 88.0, 0.02, 0.05, nr).as_dict()


def test_columns_match_schema():
    con = es.connect(":memory:")
    cols = [r[1] for r in con.execute("PRAGMA table_info(events)")]
    assert cols == list(SCHEMA["properties"])          # 順序也一樣，INSERT 用位置
    assert set(SCHEMA["required"]) == set(cols)


def test_enums_match_code():
    p = SCHEMA["properties"]
    assert p["type"]["enum"] == es.TYPES
    assert set(p["source"]["enum"]) == set(es.SOURCES)
    sql = es.SCHEMA
    for v in p["review_status"]["enum"] + p["type"]["enum"] + p["source"]["enum"]:
        assert f"'{v}'" in sql                          # SQLite 的 CHECK 也允許同一組值
    assert p["quality"]["properties"]["state"]["enum"] == [OK, DEGRADED, UNAVAILABLE]


def test_rows_written_by_tracker_validate():
    con = es.connect(":memory:")
    tr = es.StateTracker(con, "replay", "rf_S01+S02_to_S03+S03b")
    t = 1_797_000_000.0
    seq = [("empty", None, q(OK))] * 5 + [("active", 0.8, q(OK))] * 5 + [("still", 0.6, q(DEGRADED))] * 5 \
        + [("active", 0.7, q(UNAVAILABLE, float("nan")))] * 3 + [("lying", 0.9, q(OK))] * 5
    for i, (st, p, qq) in enumerate(seq):
        tr.observe(t + i, st, p, qq)
    tr.alarm(t + 20, 0.69, notified=True, quality=q(OK))
    tr.close(t + 30)
    rows = [dict(r) for r in con.execute("SELECT * FROM events ORDER BY start_ts")]
    assert {r["type"] for r in rows} >= {"empty", "active", "still", "unavailable", "lying", "fall_alert"}
    for r in rows:
        r["quality"] = json.loads(r["quality"]) if r["quality"] else None
        assert check(r, SCHEMA) == [], r
    fa = next(r for r in rows if r["type"] == "fall_alert")
    assert fa["end_ts"] == fa["start_ts"] and fa["notified"] == 1 and fa["review_status"] == "pending"
    un = next(r for r in rows if r["type"] == "unavailable")
    assert un["confidence"] is None and un["quality"]["noise_ratio"] is None


def test_checker_rejects_bad_rows():
    good = {"event_id": "0b6f1f4e-9a7e-4c1b-8d2a-3f4e5a6b7c8d", "device_id": "bath-01", "type": "fall_alert",
            "start_ts": 1.0, "end_ts": 1.0, "confidence": 0.5, "quality": None, "model_version": None,
            "notified": 0, "review_status": "pending", "source": "live"}
    assert check(good, SCHEMA) == []
    assert check(dict(good, type="fall"), SCHEMA)
    assert check(dict(good, confidence=1.5), SCHEMA)
    assert check(dict(good, extra=1), SCHEMA)
    assert check({k: v for k, v in good.items() if k != "source"}, SCHEMA)
