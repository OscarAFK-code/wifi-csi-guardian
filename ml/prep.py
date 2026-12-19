"""
prep.py — 前處理（訓練、評估、即時推論共用同一份）
用法：
  python ml/prep.py data/raw/nb/S01_20261201          # 產生 data/processed/nb/S01.npz
  python ml/prep.py data/raw/nb/S0*_2026*              # 一次處理多個 session

流程（每一步都只用「過去」的資料，即時系統可以照做）：
  1. 讀 csi.csv：原始 int8，256 個數字 = HT-LTF 128 個子載波 ×（虛, 實）
  2. 振幅，只留 114 個有效子載波（VALID_SC 寫死，不從資料算 → 每天、每個 session、即時都一樣）
  3. 每封包正規化 × 100（單位 %）：除掉「整包 ×2 / ×½ 的跳檔」
  4. 時間軸用 B 的 local_ts（微秒，B 收到封包的時刻），再換算成 Mac 時間去對標籤
     （Mac 收到的時間會被 USB 批次傳送拖慢，local_ts 比較準）
  5. 線性內插到固定 100 Hz：補上掉的封包，也把 A 的 90.9 筆/秒變成整數取樣率
  6. 因果平滑（causal_smooth）和動作指數（motion_index）在讀檔後做，參數可以調，
     存檔只存第 5 步的結果

類比：這支程式像 C 的 #include 共用標頭——訓練和即時推論都呼叫同一組函式，
不會出現「訓練用 A 版前處理、上線用 B 版」的 bug。
"""
import argparse
import glob
import gzip
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from csi_common import unwrap_us  # noqa: E402

FS = 100                    # 重新取樣後的取樣率（Hz）
N_RAW = 256                 # csi_recv_custom 每筆 256 個數字（只有 HT-LTF）
# 有效子載波：S01 實測平均振幅 > 1 的 114 個。0、1、127 是兩邊的保護頻帶，59～69 是中間的 DC／空白
VALID_SC = np.r_[2:59, 70:127]
MAX_GAP = 0.2               # 兩筆封包相隔超過 0.2 秒，中間內插出來的點標成無效
PROCESSED = os.path.join(ROOT, "data", "processed")


# ---------------- 讀檔 ----------------
def load_csv(path):
    """快速讀 csi.csv（csi_recv_custom 格式；.csv.gz 也可以）。回傳 dict：th, lts, ids, agc, fft, raw(N×256 int16)"""
    th, lts, ids, agc, fft, raws = [], [], [], [], [], []
    n_bad = 0
    opener = gzip.open if str(path).endswith(".gz") else open     # data/replay/ 的展示用重播檔是壓縮過的
    with opener(path, "rt", encoding="utf-8") as f:
        cols = None
        for line in f:
            if line.startswith("#"):
                continue
            if cols is None:
                cols = line.strip().split(",")
                if cols != ["t_host", "local_ts", "id", "rssi", "agc_gain", "fft_gain", "comp_gain", "raw"]:
                    raise ValueError(f"看不懂的欄位：{cols}")
                continue
            q = line.rstrip("\n").split(",", 7)
            if len(q) != 8 or q[7].count(" ") != N_RAW - 1 or not q[2].isdigit():
                n_bad += 1      # 傳輸不完整的行，或官方韌體的 384 格式（不支援，兩版資料不能混用）
                continue
            th.append(q[0]); lts.append(q[1]); ids.append(q[2]); agc.append(q[4]); fft.append(q[5])
            raws.append(q[7])
    if not raws:
        raise ValueError(f"{path} 沒有 csi_recv_custom 格式的資料")
    raw = np.fromstring(" ".join(raws), dtype=np.int16, sep=" ").reshape(-1, N_RAW)
    return {"th": np.array(th, float), "lts": np.array(lts, np.int64), "ids": np.array(ids, np.int64),
            "agc": np.array(agc, int), "fft": np.array(fft, int), "raw": raw, "n_bad": n_bad}


# ---------------- 共用的訊號處理（即時系統也呼叫這些） ----------------
def amp_norm(raw):
    """原始 int8（N×256）→ 每封包正規化的振幅（N×114，單位 %，每列平均 = 100）"""
    seg = raw.astype(np.float32)
    amp = np.sqrt(seg[:, 0::2] ** 2 + seg[:, 1::2] ** 2)[:, VALID_SC]    # 先虛部、再實部
    return 100 * amp / np.maximum(amp.mean(axis=1, keepdims=True), 1e-6)


def segments(lts, agc, fft, min_len=FS * 10):
    """依「B 重開」切段：local_ts 往回跳（但不是 32 位元溢位）或增益改變，就是重開過。
    local_ts 是有號 32 位元微秒，每 35.8 分鐘會從 +2^31 跳到 -2^31，那不是重開。"""
    d = np.diff(lts)
    reboot = ((d < 0) & (d > -(1 << 31))) | (np.diff(agc) != 0) | (np.diff(fft) != 0)
    cuts = np.r_[0, np.where(reboot)[0] + 1, len(lts)]
    return [(s, e) for s, e in zip(cuts[:-1], cuts[1:]) if e - s >= min_len]


def to_grid(th, lts, x):
    """一段（中間沒重開）的資料 → 固定 100 Hz。
    回傳 t（Mac 時間，秒）、內插後的 x、ok（附近有真的封包＝True）"""
    tb = unwrap_us(lts) / 1e6                      # B 的時鐘（秒）
    c1, c0 = np.polyfit(tb, th, 1)                 # Mac 時間 ≈ c1 × B 時鐘 + c0（S01：漂移 4.7 ppm，殘差 0.5 ms）
    tp = c1 * tb + c0
    if np.any(np.diff(tp) <= 0):
        keep = np.r_[True, np.diff(tp) > 0]
        tp, x = tp[keep], x[keep]
    t = np.arange(np.ceil(tp[0] * FS), np.floor(tp[-1] * FS) + 1) / FS
    xg = np.empty((len(t), x.shape[1]), np.float32)
    for j in range(x.shape[1]):
        xg[:, j] = np.interp(t, tp, x[:, j])
    k = np.clip(np.searchsorted(tp, t), 1, len(tp) - 1)
    ok = (tp[k] - tp[k - 1]) <= MAX_GAP
    return t, xg, ok, (c1, c0)


def causal_smooth(x, n):
    """因果移動平均：每一點 = 自己和前面共 n 點的平均（只用過去，即時也能做）。n=1 就是不平滑。"""
    if n <= 1:
        return x
    c = np.cumsum(x, axis=0, dtype=np.float64)
    out = np.empty(x.shape, np.float32)
    out[:n] = c[:n] / np.arange(1, n + 1).reshape(-1, *([1] * (x.ndim - 1)))
    out[n:] = (c[n:] - c[:-n]) / n
    return out


def motion_index(x, win, hop):
    """動作指數：每 hop 點算一次，看「到這一點為止」的 win 點（因果）。
    每個子載波算標準差，再對子載波平均。回傳 (每個值對應的 sample index, 值)"""
    idx = np.arange(win - 1, len(x), hop)
    mi = np.array([x[i - win + 1:i + 1].std(axis=0).mean() for i in idx], np.float32)
    return idx, mi


# ---------------- 處理一個 session ----------------
def process(folder, out_dir=PROCESSED, allow_test=False):
    folder = folder.rstrip("/")
    meta = json.load(open(os.path.join(folder, "meta.json"), encoding="utf-8"))
    if meta.get("test") and not allow_test:
        print(f"跳過 {folder}：試跑資料（要處理加 --allow-test）")
        return None
    if meta.get("firmware") != "csi_recv_custom":
        raise ValueError(f"{folder} 不是 csi_recv_custom 的資料，不能和新資料混用")
    d = load_csv(os.path.join(folder, "csi.csv"))
    labels = os.path.join(folder, "labels_aligned.csv")
    if not os.path.exists(labels):
        raise FileNotFoundError(f"找不到 {labels}：先跑 python tools/check_session.py {folder}")
    with open(labels, encoding="utf-8") as f:
        next(f)
        t_lab = [float(v) for line in f for v in line.split(",")[:2]]
    t_lab0, t_lab1 = min(t_lab), max(t_lab)

    x = amp_norm(d["raw"])
    ts, xs, oks, segs, info = [], [], [], [], []
    for k, (s, e) in enumerate(segments(d["lts"], d["agc"], d["fft"])):
        if d["th"][e - 1] < t_lab0 or d["th"][s] > t_lab1:
            continue                                  # 這段完全沒有標籤（例如開頭校正前），不要
        t, xg, ok, (c1, c0) = to_grid(d["th"][s:e], d["lts"][s:e], x[s:e])
        ids = d["ids"][s:e]
        dif = np.diff(ids)
        lost = int(np.sum(dif[(dif > 1) & (dif < 1000)] - 1))
        info.append({"packets": int(e - s), "seconds": round(float(t[-1] - t[0]), 1),
                     "loss_pct": round(100 * lost / (e - s + lost), 2),
                     "a_rate_hz": round(float((ids[-1] - ids[0]) / (d["th"][e - 1] - d["th"][s])), 2),
                     "gain": f"{d['agc'][s]}/{d['fft'][s]}", "clock_ppm": round((c1 - 1) * 1e6, 1),
                     "invalid_pct": round(100 * float(np.mean(~ok)), 3)})
        ts.append(t); xs.append(xg); oks.append(ok); segs.append(np.full(len(t), len(segs), np.int8))
    if not ts:
        raise ValueError(f"{folder} 沒有和標籤重疊的資料")
    out = os.path.join(out_dir, meta["bath"], f"{meta['session']}.npz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    m = {"bath": meta["bath"], "session": meta["session"], "subjects": meta["subjects"],
         "source": os.path.relpath(folder, ROOT), "fs": FS, "valid_sc": VALID_SC.tolist(),
         "segments": info, "bad_lines": d["n_bad"]}
    np.savez_compressed(out, t=np.concatenate(ts), x=np.concatenate(xs).astype(np.float16),
                        ok=np.concatenate(oks), seg=np.concatenate(segs), meta=json.dumps(m, ensure_ascii=False))
    print(f"✓ {m['source']} → {os.path.relpath(out, ROOT)}")
    for k, s in enumerate(info):
        print(f"   段 {k}：{s['packets']} 筆、{s['seconds'] / 60:.1f} 分鐘、掉包 {s['loss_pct']}%、"
              f"A 發送 {s['a_rate_hz']} 筆/秒、增益 {s['gain']}、時鐘漂移 {s['clock_ppm']} ppm、"
              f"內插超過 {MAX_GAP} 秒的點 {s['invalid_pct']}%")
    return out


def main():
    ap = argparse.ArgumentParser(description="CSI 前處理：csi.csv → data/processed/<浴室>/<session>.npz")
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--allow-test", action="store_true", help="試跑資料（S00）也處理")
    args = ap.parse_args()
    for pat in args.folders:
        for folder in sorted(glob.glob(pat)) or [pat]:
            process(folder, allow_test=args.allow_test)


if __name__ == "__main__":
    main()
