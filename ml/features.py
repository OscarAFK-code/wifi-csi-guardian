"""
features.py — Random Forest 用的「手工特徵」：每個 2 秒視窗（200 點 × 114 子載波）→ 一列數字
像體檢報告：不給醫生看整段錄影，而是整理成「心跳、血壓、血糖…」幾十個數字。
特徵分 5 組（報告裡用來說明「哪一類資訊最有用」）：
  motion   動得多大：每個子載波隨時間的標準差（就是動作指數的各種統計）
  profile  時間上的變化：把 2 秒切成 4 段，看「先大後小」（跌倒）還是「一直動」（走路）
  freq     動得多快：主成分的頻譜，各頻帶佔多少能量
  shape    人在哪裡、什麼姿勢：114 個子載波的平均振幅形狀，和「空房間」差多少
  context  前面發生過什麼（因果，只看過去 10 秒）：之前的動作指數。用 --context 開關做比較
"""
import numpy as np

from dataset import FS

N_SC = 114
BANDS = np.array_split(np.arange(N_SC), 12)          # 114 個子載波分成 12 組，算形狀差
FREQ_BANDS = [(0.5, 2), (2, 5), (5, 10), (10, 25)]   # Hz
CTX_SEC = 10.0

NAMES = (["motion_sd_mean", "motion_sd_median", "motion_sd_p90", "motion_sd_max",
          "motion_diff_mean", "motion_diff_p95", "motion_diff_max"]
         + [f"profile_mi_q{i}" for i in range(4)]
         + ["profile_mi_max", "profile_argmax", "profile_last_over_max", "profile_first_over_max",
            "profile_max_over_min"]
         + ["freq_pc1_ratio", "freq_log_power"] + [f"freq_{a}_{b}hz" for a, b in FREQ_BANDS]
         + [f"shape_b{k}" for k in range(len(BANDS))] + ["shape_corr", "shape_mad"])
CTX_NAMES = ["context_mi_max", "context_mi_mean", "context_mi_p90", "context_sec_since_peak"]


def window_features(xw, calib):
    """xw：(200, 114) 一個視窗；calib：(114,) 空房間的平均形狀"""
    f = []
    sd = xw.std(axis=0)
    d = np.abs(np.diff(xw, axis=0)).mean(axis=1)            # 每個時間點的變化量（對子載波平均）
    f += [sd.mean(), np.median(sd), np.percentile(sd, 90), sd.max(), d.mean(), np.percentile(d, 95), d.max()]
    q = xw.reshape(4, -1, xw.shape[1]).std(axis=1).mean(axis=1)   # 4 個 0.5 秒的動作指數
    mx = max(q.max(), 1e-6)
    f += list(q) + [q.max(), float(q.argmax()), q[-1] / mx, q[0] / mx, q.max() / max(q.min(), 1e-6)]
    xc = xw - xw.mean(axis=0)
    u, sv, _ = np.linalg.svd(xc, full_matrices=False)
    pc1 = u[:, 0] * sv[0]
    p = np.abs(np.fft.rfft(pc1)) ** 2
    fr = np.fft.rfftfreq(len(pc1), 1 / FS)
    tot = max(p[1:].sum(), 1e-9)
    f += [sv[0] ** 2 / max((sv ** 2).sum(), 1e-9), np.log10(tot)]
    f += [p[(fr >= a) & (fr < b)].sum() / tot for a, b in FREQ_BANDS]
    prof = xw.mean(axis=0)
    dp = prof - calib
    f += [dp[b].mean() for b in BANDS] + [np.corrcoef(prof, calib)[0, 1], np.abs(dp).mean()]
    return f


def context_features(tc_end, tm, mi, base):
    """視窗結束前 10 秒（不含這個視窗的 2 秒）的動作指數統計。base = 校正時的動作指數，用來換成倍數"""
    a, b = np.searchsorted(tm, [tc_end - CTX_SEC, tc_end - 2.0])
    v = mi[a:b]
    if len(v) == 0:
        return [0.0, 0.0, 0.0, CTX_SEC]
    k = int(np.argmax(v))
    return [v.max() / base, v.mean() / base, np.percentile(v, 90) / base, tc_end - tm[a + k]]


def session_features(s, starts, calib, win=2 * FS, context=None):
    """一個 session 的一批視窗 → 特徵矩陣 (n, 特徵數)。context=(tm, mi, base) 時多加 context 特徵"""
    X = np.empty((len(starts), len(NAMES) + (len(CTX_NAMES) if context else 0)), np.float32)
    for i, st in enumerate(starts):
        row = window_features(s.x[st:st + win], calib)
        if context:
            row += context_features(s.t[st + win - 1], *context)
        X[i] = row
    return X


def names(context=False):
    return NAMES + (CTX_NAMES if context else [])
