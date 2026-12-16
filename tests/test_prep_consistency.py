"""W7：前處理與「離線＝即時」一致性（合成 CSI，不需要板子、真實資料或模型）

訓練（離線，prep.py → dataset.py → candidates.py）和即時系統（realtime.Engine，一批一批收封包）
必須算出一樣的東西，否則離線量到的成績不能代表現場的系統（CLAUDE.md「訓練資料原則」最後一條）。
真實資料的對照見 ml/realtime_check.py（results/realtime_check_S03+S03b.json）。
"""
import numpy as np
import pytest

pytest.importorskip("scipy")
import candidates as cands  # noqa: E402
import prep  # noqa: E402
import realtime as rt  # noqa: E402
import synth  # noqa: E402

FALL_T = 72.0      # synth.fall_scenario(1) 的跌倒時間（從檔案開頭算，秒）


# ---------------- 前處理 ----------------
def test_valid_subcarriers():
    sc = prep.VALID_SC
    assert len(sc) == 114 and len(set(sc.tolist())) == 114
    assert {0, 1, 127}.isdisjoint(sc)                     # 兩邊保護頻帶
    assert set(range(59, 70)).isdisjoint(sc)              # 中間 DC／空白
    assert sc.min() == 2 and sc.max() == 126


def test_amp_norm_order_and_jump_invariance():
    """每兩個數字先虛部、再實部；整包 ×2／×½（跳檔）正規化後要一模一樣"""
    raw = np.zeros((3, 256), np.int16)
    raw[:, 0::2], raw[:, 1::2] = 3, 4                    # 虛部 3、實部 4 → 振幅 5
    raw[1, 2 * 10] = 0                                    # 第 10 個子載波只剩實部 4
    a = prep.amp_norm(raw)
    assert a.shape == (3, 114)
    assert np.allclose(a.mean(axis=1), 100, atol=1e-3)    # 每列平均 = 100（單位 %）
    j = int(np.flatnonzero(prep.VALID_SC == 10)[0])
    assert a[1, j] < a[1, j + 1]                          # 振幅 4 < 5：虛實部的順序沒弄反
    base = 2 * np.random.default_rng(0).integers(5, 30, (1, 256)).astype(np.int16)   # 偶數，×½ 不會被取整
    n = prep.amp_norm(np.vstack([base, base * 2, base // 2]))
    assert np.allclose(n[0], n[1], atol=1e-4) and np.allclose(n[0], n[2], atol=1e-4)


def test_to_grid_length_and_gap_mask():
    """90 筆/秒、10 秒 → 100 Hz 格點；中間斷 1 秒的那段標成無效"""
    tb = np.r_[np.arange(0, 4, 1 / 90), np.arange(5, 10, 1 / 90)] + 100.0
    lts = np.round(tb * 1e6).astype(np.int64)
    x = np.tile(np.arange(114, dtype=np.float32), (len(tb), 1))
    t, xg, ok, (c1, c0) = prep.to_grid(tb, lts, x)
    assert abs(c1 - 1) < 1e-9 and abs(c0) < 1e-6
    assert np.allclose(np.diff(t), 1 / prep.FS)
    assert t[0] >= tb[0] and t[-1] <= tb[-1]
    assert abs(len(t) - (tb[-1] - tb[0]) * prep.FS) <= 1       # 約 999 個格點（頭尾差 1 個是浮點誤差）
    gap = (t > 104.0 + 1 / 90) & (t < 105.0)
    assert not ok[gap].any() and ok[~gap].mean() > 0.99
    assert np.allclose(xg, x[0])


def test_causal_smooth_and_motion_index_use_only_the_past():
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, (500, 114)).astype(np.float32)
    y = x.copy()
    y[300:] += 50                                         # 只改「未來」
    for n in (1, 10):
        a, b = prep.causal_smooth(x, n), prep.causal_smooth(y, n)
        assert np.allclose(a[:300], b[:300])
    assert np.allclose(prep.causal_smooth(x, 10)[20], x[11:21].mean(axis=0), atol=1e-5)
    idx, mi = prep.motion_index(x, 50, 10)
    idy, mj = prep.motion_index(y, 50, 10)
    assert idx[0] == 49 and np.all(np.diff(idx) == 10)
    keep = idx < 300
    assert np.allclose(mi[keep], mj[keep])


# ---------------- 離線 vs 即時 ----------------
def offline(d, n_smooth):
    """離線那條路（和 prep.process、dataset.mi_track 一樣的函式），時間用 B 的時鐘"""
    tb = prep.unwrap_us(d["lts"]) / 1e6
    t, xg, ok, _ = prep.to_grid(tb, d["lts"], prep.amp_norm(d["raw"]))
    sm = prep.causal_smooth(xg, n_smooth)
    idx, mi = prep.motion_index(sm, rt.MI_WIN, rt.MI_HOP)
    return t, sm, t[idx], mi


@pytest.fixture(scope="module")
def pair():
    d = synth.make(synth.fall_scenario(1))
    model = rt.BoothRule().as_model()
    _, eng = rt.replay(None, model, d=d)                  # 每批 9 筆，和 realtime_check 一樣
    return d, eng, offline(d, int(model["smooth"]))


def test_realtime_signal_equals_offline(pair):
    d, eng, (t, sm, tm, mi) = pair
    # 即時版每 0.1 秒的動作指數：時間點和數值都要和離線一樣
    assert eng.mi.g0 == 0, "測試資料太長，Buf 已經丟掉前面的資料"
    assert np.allclose(eng.mi.T, tm[:eng.mi.n], atol=1e-6)
    assert eng.mi.n >= len(tm) - 1
    assert np.allclose(eng.mi.X, mi[:eng.mi.n], rtol=1e-4, atol=1e-4)
    # 平滑後的 100 Hz 訊號（最近 120 秒都在記憶體裡）
    k = np.searchsorted(t, eng.sm.T)
    assert np.allclose(t[k], eng.sm.T, atol=1e-6)
    assert np.allclose(sm[k], eng.sm.X, rtol=1e-4, atol=1e-3)


def test_realtime_candidates_equal_offline(pair):
    """同一個校正值下，離線找到的候選與 33 個特徵，和即時版判斷用的一樣"""
    d, eng, (t, sm, tm, mi) = pair
    assert eng.cal is not None and len(eng.cands) > 0
    pk = cands.find_candidates(tm, mi, eng.cal.mi, eng.k)
    pk = [i for i in pk if tm[i] >= eng.detect_from and tm[i] + cands.POST[1] <= tm[-1]]
    t_rt = np.array([c for c, _, _ in eng.cands])
    assert len(pk) == len(t_rt)
    assert np.allclose(tm[pk], t_rt, atol=1e-6)
    S = rt._View(t, sm)
    X = np.array([cands.features(S, tm, mi, i, eng.cal) for i in pk], np.float32)
    assert X.shape[1] == len(cands.NAMES) == 33
    p_off = eng.m["fall_model"].predict_proba(X)[:, 1]
    assert np.allclose(p_off, [p for _, p, _ in eng.cands])


def test_known_fall_produces_candidate(pair):
    """第一段：已知的跌倒時間點附近（±1.5 秒，和訓練的正樣本定義一樣）一定要有候選"""
    d, eng, (t, sm, tm, mi) = pair
    t0 = d["lts"][0] / 1e6
    c = np.array([c for c, _, _ in eng.cands]) - t0
    assert np.min(np.abs(c - FALL_T)) <= cands.POS_TOL
    # 校正時段（開頭沒人 60 秒）不應該有候選
    assert np.all(c > rt.CAL_SEC)


# ---------------- 展場模式：可以縮短「倒下後」觀察窗（方案 0，決賽） ----------------
def test_booth_shorter_post_window_alarms_earlier():
    d = synth.make(synth.fall_scenario(1))
    t0 = d["lts"][0] / 1e6
    out = {}
    for end in (7.5, 5.0):
        rule = rt.BoothRule()
        rule.cfg["post_end"] = end
        eng = rt.Engine(rule.as_model(), log=lambda s: None)
        for a, b in rt.chunks(d["th"], 9):
            eng.feed(d["lts"][a:b], d["agc"][a:b], d["fft"][a:b], d["raw"][a:b])
            near = [c for c, p, al in eng.cands if al and abs(c - t0 - FALL_T) <= cands.POS_TOL]   # 不看通知冷卻
            if near and end not in out:
                out[end] = (near[0] - t0, eng.mi.T[-1] - t0)      # (候選時間, 發出警報當下的時間)
        assert end in out, f"post_end={end} 跌倒沒有警報"
        # 註：post_end=5 時，合成資料「走動 → 站定」也會觸發一次（站定 2.5～5 秒看起來像倒下後不動）
        # → 縮短觀察窗的代價是誤報，要用真實資料量（ml/booth_tune.py）
    (c75, at75), (c50, at50) = out[7.5], out[5.0]
    assert abs(c75 - c50) < 0.2                              # 同一個尖峰
    assert 7.4 <= at75 - c75 <= 8.0 and 4.9 <= at50 - c50 <= 5.5
    assert at75 - at50 >= 2.0                                # 早約 2.5 秒


def test_post_window_param_matches_realtime():
    """改了觀察窗之後，離線（session 層級）和即時算出的特徵仍然一樣"""
    d = synth.make(synth.fall_scenario(1))
    rule = rt.BoothRule()
    rule.cfg["post_end"] = 5.0
    m = rule.as_model()
    _, eng = rt.replay(None, m, d=d)
    t, sm, tm, mi = offline(d, int(m["smooth"]))
    pk = cands.find_candidates(tm, mi, eng.cal.mi, eng.k)
    pk = [i for i in pk if tm[i] >= eng.detect_from and tm[i] + 5.0 <= tm[-1]]
    assert np.allclose(tm[pk], [c for c, _, _ in eng.cands], atol=1e-6)
    X = np.array([cands.features(rt._View(t, sm), tm, mi, i, eng.cal, m["post"]) for i in pk], np.float32)
    assert np.allclose(m["fall_model"].predict_proba(X)[:, 1], [p for _, p, _ in eng.cands])
