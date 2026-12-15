"""合成 CSI（測試用，不是真實資料、不拿來訓練或報告成績）
產生和 prep.load_csv() 一樣格式的 dict：th, lts, ids, agc, fft, raw(N×256 int16)
情境用一串 (秒數, 動作強度, 形狀) 描述，例如：
  [(60, 0.0, "empty"), (5, 0.0, "stand"), (0.8, 6.0, "fall"), (15, 0.0, "lying")]
動作強度 0 = 只有底噪；形狀不同 = 人在不同位置（子載波的樣子不一樣）
"""
import numpy as np

FS_PKT = 90.0


def make(segments, seed=0, noise=0.015, t0=1_700_000_000.0):
    rng = np.random.default_rng(seed)
    k = np.arange(128)
    base = 40 + 12 * np.sin(k / 9.0) + 6 * np.cos(k / 4.0)          # 空間的「指紋」
    shapes = {}
    rows, th = [], []
    t = 0.0
    for dur, motion, shape in segments:
        if shape not in shapes:
            shapes[shape] = 0.0 if shape == "empty" else rng.normal(0, 0.10, 128)
        n = int(round(dur * FS_PKT))
        tt = t + np.arange(n) / FS_PKT
        pat = rng.normal(0, 1, (4, 128))
        frq = rng.uniform(0.5, 3.0, 4)
        for i in range(n):
            wob = sum(np.sin(2 * np.pi * frq[j] * tt[i] + j) * pat[j] for j in range(4)) / 2.0
            amp = base * (1 + shapes[shape] + motion * 0.05 * wob + rng.normal(0, noise, 128))
            ph = rng.uniform(-np.pi, np.pi, 128)
            z = np.clip(amp, 1, 127) * np.exp(1j * ph)
            r = np.empty(256)
            r[0::2], r[1::2] = np.clip(np.round(z.imag), -127, 127), np.clip(np.round(z.real), -127, 127)
            rows.append(r)
        th.append(tt)
        t += dur
    th = np.concatenate(th)
    n = len(th)
    return {"th": t0 + th, "lts": (th * 1e6).astype(np.int64) + 5_000_000, "ids": np.arange(n, dtype=np.int64),
            "agc": np.full(n, 49), "fft": np.full(n, -32), "raw": np.array(rows, np.int16), "n_bad": 0}


def subset(d, keep):
    """人為掉包：只留 keep（bool 陣列）的封包"""
    return {k: (v[keep] if isinstance(v, np.ndarray) and len(v) == len(keep) else v) for k, v in d.items()}


def fall_scenario(n_falls=2, calib=60):
    seg = [(calib, 0.0, "empty")]
    for i in range(n_falls):
        seg += [(8, 2.0, f"walk{i}"), (4, 0.0, f"stand{i}"), (0.8, 8.0, f"fall{i}"), (14, 0.0, f"lying{i}"),
                (6, 2.0, f"up{i}")]
    return seg
