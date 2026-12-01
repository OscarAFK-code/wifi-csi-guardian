"""
csi_common.py — 共用的 CSI 解析函式
esp-csi 的 csi_recv 範例每個封包印一行：
    CSI_DATA,<欄位...>,"[虛,實,虛,實,...]"
開機時會印一行表頭：type,id,mac,rssi,...,data
欄位順序依晶片不同，所以用表頭動態對應，不寫死。
"""
import numpy as np

import re

N_LLTF_VALUES = 128   # LLTF 段：64 個子載波 × (虛, 實)
N_HTLTF_VALUES = 256  # HT-LTF 段：128 個子載波 × (虛, 實)
# ESP32-S3 + HT40 實測：
#   官方 csi_recv     → 陣列 384 = LLTF(128) + HT-LTF(256)，數值已乘 compensate_gain
#   csi_recv_custom   → 陣列 256 = 只有 HT-LTF，原始 int8，增益已鎖定
# LLTF 那段幾乎沒用，有用的是 HT-LTF 的 128 個子載波。
# 沒抓到表頭時的備用欄位（依欄位數自動判斷是哪一版韌體）
DEFAULT_HEADER = ("type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,"
                  "aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,"
                  "secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data").split(",")
# csi_recv_custom：在 len 前面多了 agc_gain、fft_gain，不再每筆另外印 gain 行
DEFAULT_HEADER_CUSTOM = DEFAULT_HEADER[:22] + ["agc_gain", "fft_gain"] + DEFAULT_HEADER[22:]
_HEADERS_BY_FIELDS = {len(h) - 1: h for h in (DEFAULT_HEADER, DEFAULT_HEADER_CUSTOM)}
_GAIN_RE = re.compile(r"compensate_gain ([\d.]+), agc_gain (-?\d+), fft_gain (-?\d+)")


class CSIParser:
    def __init__(self):
        self.header = None  # 從開機訊息抓到的欄位名稱
        self.gain = (None, None, None)  # 最近一次 compensate_gain, agc_gain, fft_gain

    def feed(self, line: str):
        """傳入一行文字。是 CSI 資料就回傳 dict，否則回傳 None。"""
        line = line.strip()
        if "compensate_gain" in line:
            m = _GAIN_RE.search(line)
            if m:
                self.gain = (float(m.group(1)), int(m.group(2)), int(m.group(3)))
            return None
        if line.startswith("type,") and "data" in line:
            self.header = line.split(",")
            return None
        if not line.startswith("CSI_DATA"):
            return None
        idx = line.find('"[')
        if idx < 0 or not line.endswith(']"'):
            return None  # 傳輸不完整的行
        head = line[:idx].rstrip(",").split(",")
        try:
            raw = np.array(line[idx + 2:-2].split(","), dtype=np.int16)
        except (ValueError, OverflowError):  # 序列埠亂碼：數字黏在一起超出 int16（12/01 demo 讀取執行緒因此當掉）
            return None
        if raw.size < 2 or raw.size % 2:
            return None

        info = {"raw": raw, "comp_gain": self.gain[0], "agc_gain": self.gain[1],
                "fft_gain": self.gain[2]}
        hdr = self.header
        if hdr is None or len(hdr) - 1 != len(head):
            # 沒抓到表頭（或表頭和這行對不上，例如中途換了韌體）→ 依欄位數用備用表頭，不必每次按 RST
            hdr = _HEADERS_BY_FIELDS.get(len(head))
        if hdr:
            # 表頭第一欄是 type，對應資料行的 "CSI_DATA"
            for name, val in zip(hdr, head):
                info[name] = val
        else:
            # 沒抓到表頭：各晶片前四欄都是 type,id,mac,rssi，至少 RSSI 拿得到
            if len(head) > 3:
                info["rssi"] = head[3]
        for k in ("id", "rssi", "local_timestamp", "len"):
            info[k] = _to_int(info.get(k))
        for k in ("agc_gain", "fft_gain"):  # csi_recv_custom 把 gain 放在行內（字串）
            if isinstance(info[k], str):
                info[k] = _to_int(info[k])
        return info


def _to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def csi_segment(raw: np.ndarray, segment: str = "auto") -> np.ndarray:
    """選出要用的 CSI 段。依陣列長度判斷：
      384（官方 csi_recv）    → LLTF = 前 128 個，HT-LTF = 第 128～383 個
      256（csi_recv_custom）  → 整段都是 HT-LTF（本專案只用 HT40，所以 256 不會是 HT20 的 LLTF+HT-LTF）
      其他（例如 128）        → 只有 LLTF
    auto：有 HT-LTF 就用 HT-LTF，否則用 LLTF。也可以指定 "lltf" 或 "htltf"。"""
    n = raw.size
    if n >= N_LLTF_VALUES + N_HTLTF_VALUES:
        lltf, htltf = raw[:N_LLTF_VALUES], raw[N_LLTF_VALUES:N_LLTF_VALUES + N_HTLTF_VALUES]
    elif n == N_HTLTF_VALUES:
        lltf, htltf = None, raw
    else:
        lltf, htltf = raw[:N_LLTF_VALUES], None
    seg = {"lltf": lltf, "htltf": htltf}.get(segment, htltf if htltf is not None else lltf)
    if seg is None:
        raise ValueError(f"長度 {n} 的陣列沒有 {segment} 段")
    return seg


def amplitude(raw: np.ndarray, segment: str = "auto") -> np.ndarray:
    """換算振幅。每兩個數字：先虛部、再實部。振幅 = sqrt(實^2 + 虛^2)"""
    seg = csi_segment(raw, segment).astype(np.float32)
    imag, real = seg[0::2], seg[1::2]
    return np.sqrt(real ** 2 + imag ** 2)


def valid_subcarrier_mask(amp_matrix: np.ndarray, thresh: float = 1.0) -> np.ndarray:
    """用資料自動找出保護頻帶（平均振幅幾乎是 0 的子載波），回傳要保留的 mask。"""
    return amp_matrix.mean(axis=0) > thresh


def normalize_packets(amp_matrix: np.ndarray, mask: np.ndarray = None) -> np.ndarray:
    """每個封包除以自己的平均振幅（只用有效子載波算平均）→ 相對振幅，每個封包平均 = 1。
    為什麼要做：csi_recv_custom 鎖定增益後，約 17% 的封包整包振幅剛好變成 2 倍（6 dB），
    而且標頭欄位完全看不出來（2026/11/28 實測）。這種「整包一起縮放」會讓沒人時的動作指數
    虛高約 14 倍；正規化後只留下子載波之間的形狀變化（沒人時只剩約 2% 的變動）。
    ⚠ 訓練和即時推論都必須用這個函式，前處理才會一致。"""
    a = amp_matrix.astype(np.float32)
    ref = a[:, mask] if mask is not None else a
    mean = ref.mean(axis=1, keepdims=True)
    return a / np.maximum(mean, 1e-6)


def motion_index(amp_matrix: np.ndarray) -> float:
    """動作指數：每個子載波振幅的標準差，再對子載波取平均。"""
    if amp_matrix.shape[0] < 2:
        return 0.0
    return float(amp_matrix.std(axis=0).mean())


def unwrap_us(ts: np.ndarray) -> np.ndarray:
    """ESP32 的 local_timestamp 是 32 位元微秒，這裡把溢位攤平。
    csi_recv_custom 印的是「有號」整數：每 35.8 分鐘從 +2^31 跳到 -2^31（2026/12/01 S01 實測），
    往回跳超過 2^31 就當成溢位。B 重開時 local_ts 也會往回跳，但幅度比較小，要先依重開切段（見 ml/prep.py）。"""
    ts = ts.astype(np.int64)
    d = np.diff(ts)
    wraps = np.concatenate([[0], np.cumsum(d < -(1 << 31))])
    return ts + wraps * (1 << 32)
