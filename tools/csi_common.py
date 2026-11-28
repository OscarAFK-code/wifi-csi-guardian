"""
csi_common.py — 共用的 CSI 解析函式
esp-csi 的 csi_recv 範例每個封包印一行：
    CSI_DATA,<欄位...>,"[虛,實,虛,實,...]"
開機時會印一行表頭：type,id,mac,rssi,...,data
欄位順序依晶片不同，所以用表頭動態對應，不寫死。
"""
import numpy as np

import re

N_LLTF_VALUES = 128  # LLTF 段：64 個子載波 × (虛, 實)
# ESP32-S3 + HT40 實測：陣列 384 = LLTF(128) + HT-LTF(256)。
# LLTF 那段幾乎全是 0/±1（沒用），有用的是 HT-LTF 的 128 個子載波。
# 沒抓到表頭時的備用欄位（使用者 ESP32-S3 + esp-csi csi_recv 實測的表頭）
DEFAULT_HEADER = ("type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,"
                  "aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,"
                  "secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data").split(",")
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
        except ValueError:
            return None
        if raw.size < 2 or raw.size % 2:
            return None

        info = {"raw": raw, "comp_gain": self.gain[0], "agc_gain": self.gain[1],
                "fft_gain": self.gain[2]}
        hdr = self.header
        if hdr is None and len(head) == len(DEFAULT_HEADER) - 1:
            hdr = DEFAULT_HEADER  # 欄位數吻合就用備用表頭，不必每次按 RST
        if hdr:
            # 表頭第一欄是 type，對應資料行的 "CSI_DATA"
            for name, val in zip(hdr, head):
                info[name] = val
        else:
            # 沒抓到表頭：各晶片前四欄都是 type,id,mac,rssi，至少 RSSI 拿得到
            if len(head) > 3:
                info["rssi"] = head[3]
        info["rssi"] = _to_int(info.get("rssi"))
        info["local_timestamp"] = _to_int(info.get("local_timestamp"))
        info["len"] = _to_int(info.get("len"))
        return info


def _to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def csi_segment(raw: np.ndarray, segment: str = "auto") -> np.ndarray:
    """選出要用的 CSI 段。
    auto：陣列 >= 384（HT40）用 HT-LTF（第 128～383 個數字，128 個子載波）；否則用 LLTF（前 128 個）。
    也可以指定 "lltf" 或 "htltf"。"""
    if segment == "lltf" or (segment == "auto" and raw.size < 384):
        return raw[:N_LLTF_VALUES]
    return raw[N_LLTF_VALUES:N_LLTF_VALUES + 256]


def amplitude(raw: np.ndarray, segment: str = "auto") -> np.ndarray:
    """換算振幅。每兩個數字：先虛部、再實部。振幅 = sqrt(實^2 + 虛^2)"""
    seg = csi_segment(raw, segment).astype(np.float32)
    imag, real = seg[0::2], seg[1::2]
    return np.sqrt(real ** 2 + imag ** 2)


def valid_subcarrier_mask(amp_matrix: np.ndarray, thresh: float = 1.0) -> np.ndarray:
    """用資料自動找出保護頻帶（平均振幅幾乎是 0 的子載波），回傳要保留的 mask。"""
    return amp_matrix.mean(axis=0) > thresh


def motion_index(amp_matrix: np.ndarray) -> float:
    """動作指數：每個子載波振幅的標準差，再對子載波取平均。"""
    if amp_matrix.shape[0] < 2:
        return 0.0
    return float(amp_matrix.std(axis=0).mean())


def unwrap_us(ts: np.ndarray) -> np.ndarray:
    """ESP32 的 local_timestamp 是 32 位元微秒，約 71 分鐘會溢位歸零，這裡把它攤平。"""
    ts = ts.astype(np.int64)
    d = np.diff(ts)
    wraps = np.concatenate([[0], np.cumsum(d < -(1 << 31))])
    return ts + wraps * (1 << 32)
