"""
candidates.py — 兩段式跌倒偵測的第一段：找「可能是跌倒」的時刻，算它前後的特徵
  第一段（候選）：動作指數出現尖峰（≥ 校正值的 K_CAND 倍，彼此至少隔 1 秒）。門檻放低，寧可多抓
  第二段（確認）：看尖峰前 4 秒、尖峰本身、尖峰後 2.5～7.5 秒，交給模型判斷是不是跌倒（train_rf.py）
為什麼要兩段：只看 2 秒視窗，跌倒和快速坐下、蹲下幾乎一樣（S01：尖峰高度 AUC 0.54），
分得開的資訊在「之後」——有沒有躺著不動、子載波形狀有沒有變成「人在地上」的樣子。
類比：先用金屬探測器在機場大量篩（候選），再由安檢人員打開包包看（確認）。
警報會在尖峰後約 7.5 秒發出（和規則 B 一樣）。
"""
import numpy as np
from scipy.signal import find_peaks

from dataset import C, _span
from events import MATCH

K_CAND = 3.5            # 候選門檻 = 校正時動作指數的 3.5 倍（S01：18/18 次跌倒都有候選，見 progress.md）
MIN_GAP = 1.0           # 兩個候選至少隔 1 秒
PRE = (-4.0, -1.0)      # 尖峰前：原本在做什麼
MID = (-1.0, 2.5)       # 尖峰附近
POST = (2.5, 7.5)       # 尖峰後：有沒有躺著不動（和規則 B 一樣）
POS_TOL = 1.5           # 候選離跌倒尖峰 ≤ 1.5 秒 → 正樣本（訓練用）
N_BANDS = 12

NAMES = (["peak_x", "peak_width_s", "pre_mean_x", "pre_max_x", "pre_p10_x", "mid_mean_x", "mid_max_x",
          "post_mean_x", "post_median_x", "post_p90_x", "post_max_x",
          "post_frac_lt1.5", "post_frac_lt2", "post_frac_lt3", "peak_over_pre", "post_over_pre",
          "shape_pre_post_corr", "shape_pre_post_mad", "shape_post_calib_corr", "shape_post_calib_mad",
          "shape_pre_calib_corr"] + [f"shape_band{k}_post_minus_pre" for k in range(N_BANDS)])
BANDS = np.array_split(np.arange(114), N_BANDS)


def find_candidates(tm, mi, base, k=K_CAND):
    """回傳候選在 tm 裡的 index（動作指數的局部最高點）"""
    pk, _ = find_peaks(mi, height=k * base, distance=max(1, int(round(MIN_GAP / np.median(np.diff(tm))))))
    return pk


def _seg(tm, mi, c, rng):
    a, b = np.searchsorted(tm, [c + rng[0], c + rng[1]])
    return mi[a:b]


def features(s, tm, mi, i, cal, post=POST):
    """一個候選（tm[i]）的特徵。全部用「÷ 校正動作指數」的倍數，換天、換環境比較穩
    post：「倒下後」的觀察窗（秒）。浴室模型一律用預設 POST（凍結）；展場模式與決賽補充實驗可以縮短"""
    c, base = tm[i], cal.mi
    win_post = post
    pre, mid, post = (_seg(tm, mi, c, r) / base for r in (PRE, MID, win_post))
    pre = pre if len(pre) else np.array([mi[i] / base])
    post = post if len(post) else np.array([mi[i] / base])
    pk = mi[i] / base
    # 尖峰寬度：動作指數在一半高度以上的連續時間
    half = mi[i] / 2
    lo = i
    while lo > 0 and mi[lo - 1] >= half:
        lo -= 1
    hi = i
    while hi < len(mi) - 1 and mi[hi + 1] >= half:
        hi += 1
    width = tm[hi] - tm[lo]
    p_pre = s.x[_span(s.t, c + PRE[0], c + PRE[1])].mean(axis=0)
    p_post = s.x[_span(s.t, c + win_post[0], c + win_post[1])].mean(axis=0)
    d = p_post - p_pre
    f = [pk, width, pre.mean(), pre.max(), np.percentile(pre, 10), mid.mean(), mid.max(),
         post.mean(), np.median(post), np.percentile(post, 90), post.max(),
         np.mean(post < 1.5), np.mean(post < 2), np.mean(post < 3), pk / max(pre.mean(), 1e-6),
         post.mean() / max(pre.mean(), 1e-6),
         np.corrcoef(p_pre, p_post)[0, 1], np.abs(d).mean(), np.corrcoef(p_post, cal.profile)[0, 1],
         np.abs(p_post - cal.profile).mean(), np.corrcoef(p_pre, cal.profile)[0, 1]]
    f += [d[b].mean() for b in BANDS]
    return f


def session_candidates(s, tm, mi, cal, k=K_CAND, post=POST):
    """一個 session 的所有候選：時間、特徵、標籤（1 跌倒 / 0 不是 / -1 不確定）、受試者
    不確定 = 在跌倒的評估範圍內（尖峰前 3 秒～後 2 秒）但離尖峰超過 1.5 秒：可能是倒下前調整、倒下後的餘波，
    訓練時不用；評估時照樣算（交給 events.evaluate 判斷有沒有對上跌倒）。
    受試者 = 候選時刻「最近開始的那一列」的受試者（區塊之間的空檔算給上一個人）。"""
    idx = find_candidates(tm, mi, cal.mi, k)
    idx = idx[(tm[idx] + PRE[0] >= s.t[0]) & (tm[idx] + post[1] <= s.t[-1])]
    idx = idx[~cal.overlaps(tm[idx], half=-PRE[0])]
    peaks = np.array([f["peak"] for f in s.falls])
    row_starts = np.array([r["t_start"] for r in s.rows])
    X, y, owner, fall_id = [], [], [], []
    for i in idx:
        c = tm[i]
        X.append(features(s, tm, mi, i, cal, post))
        d = c - peaks if len(peaks) else np.array([np.inf])
        j = int(np.argmin(np.abs(d)))
        if abs(d[j]) <= POS_TOL:
            y.append(1); fall_id.append(j)
        elif MATCH[0] <= d[j] <= MATCH[1]:
            y.append(-1); fall_id.append(j)
        else:
            y.append(0); fall_id.append(-1)
        k_ = int(np.searchsorted(row_starts, c, side="right")) - 1
        owner.append(s.rows[k_]["subject"] if k_ >= 0 else "")
    return {"t": tm[idx], "X": np.array(X, np.float32), "y": np.array(y), "owner": np.array(owner),
            "fall_id": np.array(fall_id)}
