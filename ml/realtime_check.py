"""
realtime_check.py — 驗證即時系統和離線評估是不是「同一個系統」
把錄好的 csi.csv 一批一批（每批 9 筆 ≈ 0.1 秒）餵進 realtime.Engine，和離線（train_rf 的期末考）比：
  1. 候選逐一對照：離線的每個候選，即時版有沒有在 ±0.2 秒內找到；P(跌倒) 差多少
  2. 事件層級：抓到幾次跌倒、誤報幾次（events.evaluate，同一把尺）
用法：python ml/realtime_check.py S03 S03b
模擬「浴室沒人時才按下啟動」：從開頭沒人的區塊開始餵。差異來源（預期很小）：即時版只用啟動後 60 秒校正、
格點用 B 的時鐘（離線換算成 Mac 時間後再切格點，相位差 < 10 ms）
"""
import glob
import json
import os
import sys

import joblib
import numpy as np

import candidates as cands
import realtime as rt
from dataset import ROOT, calibration, load_session, mi_track
from events import evaluate, fmt, summarize
from prep import segments

sys.path.insert(0, os.path.join(ROOT, "tools"))
from csi_common import unwrap_us  # noqa: E402


def check(name, model):
    s = load_session(name, smooth=int(model["smooth"]))
    src = os.path.join(ROOT, s.meta["source"], "csi.csv")
    print(f"\n=== {name}：重播 {os.path.relpath(src, ROOT)} ===")
    r0 = next(r for r in s.rows if r["label"] == "empty" and not r["bad"])   # 開頭沒人的區塊 = 按下啟動的時刻
    d, eng = rt.replay(src, model, t_from=r0["t_start"])
    # 只看最後一段（有標籤的那段；record_session 開頭會重開 B）
    a, b = segments(d["lts"], d["agc"], d["fft"])[-1]
    last_seg = eng.seg
    tb = unwrap_us(d["lts"][a:b]) / 1e6
    c1, c0 = np.polyfit(tb, d["th"][a:b], 1)
    rt_c = [(c1 * c + c0, p, al) for sg, c, p, al in eng.all_cands if sg == last_seg]
    t_rt = np.array([c for c, _, _ in rt_c])
    p_rt = np.array([p for _, p, _ in rt_c])
    # 離線（和 train_rf 期末考一模一樣的算法）
    cal = calibration(s)
    tm, mi = mi_track(s)
    cd = cands.session_candidates(s, tm, mi, cal)
    p_off = model["fall_model"].predict_proba(cd["X"])[:, 1]
    thr = float(model["fall_threshold"])
    print(f"   校正：即時 {eng.cal.mi:.3f} vs 離線 {cal.mi:.3f}（動作指數基準）；"
          f"形狀相關 {np.corrcoef(eng.cal.profile, cal.profile)[0, 1]:.3f}")
    # 候選對照
    hit, dp, flips = 0, [], 0
    for t, p in zip(cd["t"], p_off):
        if len(t_rt) == 0:
            break
        j = int(np.argmin(np.abs(t_rt - t)))
        if abs(t_rt[j] - t) <= 0.2:
            hit += 1
            dp.append(abs(p_rt[j] - p))
            flips += (p_rt[j] >= thr) != (p >= thr)
    in_rt = np.sum(t_rt >= cd["t"].min() - 1) if len(cd["t"]) else len(t_rt)
    print(f"   候選：離線 {len(cd['t'])} 個、即時 {in_rt} 個；離線的候選有 {hit} 個在即時版 ±0.2 秒內找到"
          f"｜P(跌倒) 差：中位數 {np.median(dp):.3f}、最大 {np.max(dp):.3f}｜警報判斷不同 {flips} 個")
    r_off = evaluate(cd["t"][p_off >= thr], s)
    r_rt = evaluate(t_rt[p_rt >= thr], s)
    print(f"   離線：{fmt(summarize([r_off]))}")
    print(f"   即時：{fmt(summarize([r_rt]))}")
    return r_off, r_rt, {"name": name, "rt_cal_mi": eng.cal.mi, "off_cal_mi": cal.mi, "n_off": int(len(cd["t"])),
                         "n_rt": int(in_rt), "matched": hit, "dp_median": float(np.median(dp)),
                         "dp_max": float(np.max(dp)), "flips": int(flips)}


def main():
    names = sys.argv[1:] or ["S03", "S03b"]
    model = joblib.load(rt.MODEL)
    res = [check(n, model) for n in names]
    so, sr = summarize([r[0] for r in res]), summarize([r[1] for r in res])
    print(f"\n### 合計（{'+'.join(names)}）")
    print(f"   離線：{fmt(so)}")
    print(f"   即時：{fmt(sr)}")
    out = os.path.join(ROOT, "results", "realtime_check_" + "+".join(names) + ".json")
    slim = lambda r: {k: v for k, v in r.items() if k != "fa_where"}
    json.dump({"per_session": [r[2] for r in res], "offline": slim(so), "realtime": slim(sr)},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    print(f"結果存到 {os.path.relpath(out, ROOT)}")


if __name__ == "__main__":
    main()
