import sys, csv, numpy as np
sys.path.insert(0, sys.argv[1] + "/ml")
from prep import load_csv, VALID_SC
d = load_csv(sys.argv[2] + "/csi.csv")
rows = list(csv.DictReader(open(sys.argv[2] + "/labels_aligned.csv", encoding="utf-8")))
th = d["th"]; raw = d["raw"].astype(np.float32)
# 只用 B 重開後（增益固定）的資料
g = (d["agc"] == d["agc"][-1]) & (d["fft"] == d["fft"][-1]); first = np.argmax(g)
th, raw = th[first:], raw[first:]
im, re_ = raw[:, 0::2][:, VALID_SC], raw[:, 1::2][:, VALID_SC]
H = re_ + 1j * im
amp = np.abs(H)
sig = {}
sig["A 振幅(每封包正規化，現行)"] = 100 * amp / amp.mean(1, keepdims=True)
sig["B 振幅(不正規化，保留總功率)"] = amp
ph = np.unwrap(np.angle(H), axis=1); k = np.r_[0:57, 68:125].astype(float)
A = np.c_[k, np.ones_like(k)]; coef = np.linalg.lstsq(A, ph.T, rcond=None)[0]
sig["C 相位(線性校正後)"] = ph - (A @ coef).T
x = amp - amp.mean(0); u, s_, vt = np.linalg.svd(x[::20], full_matrices=False)
sig["D 振幅 PCA 前 3 主成分"] = x @ vt[:3].T
def motion(X, t):
    # 每 0.1 秒算 0.5 秒窗的時間 std，取子載波平均（相位用 circular 差）
    grid = np.arange(t[0] + 0.5, t[-1], 0.1); out = np.empty(len(grid))
    idx = np.searchsorted(t, grid); lo = np.searchsorted(t, grid - 0.5)
    for i, (a, b) in enumerate(zip(lo, idx)):
        out[i] = X[a:b].std(0).mean() if b - a > 5 else np.nan
    return grid, out
emp = [r for r in rows if r["label"] == "empty" and r["bad"] == "0"]
for name, X in sig.items():
    tg, m = motion(X, th)
    base = np.nanmedian(np.concatenate([m[(tg > float(r["t_start"])) & (tg < float(r["t_end"]))] for r in emp]))
    def peak(r, a=0, b=5):
        t0 = float(r["t_start"]); w = m[(tg > t0 + a) & (tg < t0 + b)]
        return np.nanmax(w) / base if len(w) else np.nan
    res = {}
    for r in rows:
        if r["bad"] != "0": continue
        key = "fall" if r["label"] == "fall" else r["detail"]
        if key in ("fall", "squat", "sit_fast", "bend_pick", "sit_floor", "walk_past", "crowd_walk", "talk"):
            res.setdefault(key, []).append(peak(r, 0, 5 if key == "fall" else float(r["t_end"]) - float(r["t_start"])))
    print(name + "：" + "  ".join(f"{k} {np.nanmedian(v):.1f}x" for k, v in res.items()))
    fv = np.array(res["fall"]); neg = np.concatenate([v for k, v in res.items() if k != "fall"])
    auc = np.mean([(f > n) + 0.5 * (f == n) for f in fv for n in neg])
    print(f"   跌倒 {np.round(np.sort(fv),1).tolist()}｜負樣本最高 5 個 {np.round(np.sort(neg)[-5:],1).tolist()}｜AUC {auc:.2f}")
