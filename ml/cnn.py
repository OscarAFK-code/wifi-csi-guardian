"""
cnn.py — 1D-CNN 的模型、輸入、訓練（train_cnn.py 和之後的即時推論共用）
輸入的排法：114 個子載波當「通道」（像彩色影像的 RGB，只是有 114 個），時間當長度；
Conv1d 沿著時間滑動，每個卷積核就是一個「係數自己學」的 FIR 濾波器。
  (A) WindowCNN：2 秒視窗，降到 50 Hz → (114, 100)，輸出 5 類
  (B) FallCNN  ：候選尖峰前 4 秒～後 7.5 秒，降到 20 Hz → (114, 230)，輸出「是跌倒」的機率
每個輸入都先減掉「空房間的形狀」（校正）再除以 SCALE：沒人時接近 0，人在哪、什麼姿勢會讓某些子載波偏離 0。
降取樣用「每 k 點平均」：前處理已經做過 0.1 秒的因果平滑，人的動作在 10 Hz 以下，20～50 Hz 夠用。
"""
import numpy as np
import torch
import torch.nn as nn

from dataset import FS, mi_track

DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
SCALE = 10.0
A_LEN, A_FACTOR = 2 * FS, 2          # (A) 200 點 → 100 點（50 Hz）
B_PRE, B_POST, B_FACTOR = 4.0, 7.5, 5  # (B) 11.5 秒 → 230 點（20 Hz）
B_JITTER = 0.5                       # (B) 訓練時隨機前後移 ≤ 0.5 秒（候選不一定剛好在尖峰上）
B_JIT_STEPS = int(B_JITTER * FS / B_FACTOR)


# ---------------- 輸入 ----------------
def motion_channel(s, cal):
    """額外的「動作指數」通道：0.5 秒動作指數（因果）內插到每個取樣點，取 log(÷ 校正值)。
    沒人 ≈ 0，大動作 ≈ 2～3。等於把「動得多大、和空房間比」這個領域知識直接交給 CNN，
    不用它從 114 個子載波自己學（S01 留一人：只給原始訊號時，跌倒誤報是 RF 的 6 倍）。"""
    tm, mi = mi_track(s, 0.5)
    return np.log(np.maximum(np.interp(s.t, tm, mi), 1e-3) / cal.mi).astype(np.float32)


def gather(s, starts, length, factor, calib, extra=None, raw=True):
    """從連續訊號切出 n 段（每段 length 點）→ 每 factor 點平均 → 減校正、除 SCALE → (n, 114, length/factor)。
    extra：每個取樣點一個值的額外通道（例如 motion_channel），接在最後 → (n, 115, …)
    raw=False：不要 114 個子載波，只留 extra → (n, 1, …)"""
    starts = np.asarray(starts, int)
    n_ch = (s.x.shape[1] if raw else 0) + (extra is not None)
    out = np.empty((len(starts), n_ch, length // factor), np.float32)
    for k in range(0, len(starts), 512):
        st = starts[k:k + 512]
        idx = st[:, None] + np.arange(length)
        parts = []
        if raw:
            w = s.x[idx].reshape(len(st), length // factor, factor, -1).mean(axis=2)
            parts.append(((w - calib) / SCALE).transpose(0, 2, 1))
        if extra is not None:
            e = extra[idx].reshape(len(st), length // factor, factor).mean(axis=2)
            parts.append(e[:, None, :])
        out[k:k + 512] = np.concatenate(parts, axis=1)
    return out


INPUTS = ("raw", "raw+mi", "mi")   # 114 個子載波／再加動作指數通道／只有動作指數通道
DEFAULT_A, DEFAULT_B = "raw+mi", "raw+mi"


def _opts(mode, s, cal):
    if mode not in INPUTS:
        raise ValueError(mode)
    return {"extra": motion_channel(s, cal) if "mi" in mode else None, "raw": mode != "mi"}


def window_inputs(s, starts, cal, mode="raw+mi"):
    """(A) 2 秒視窗 → (n, 通道, 100)"""
    return gather(s, starts, A_LEN, A_FACTOR, cal.profile, **_opts(mode, s, cal))


def segment_inputs(s, times, cal, mode="raw+mi"):
    """(B) 候選時間 → 前 4.5 秒到後 8 秒（多留前後各 0.5 秒給訓練時的隨機平移）→ (n, 通道, 250)"""
    length = int(round((B_PRE + B_POST + 2 * B_JITTER) * FS))
    st = np.searchsorted(s.t, np.asarray(times, float) - B_PRE - B_JITTER)
    st = np.clip(st, 0, len(s.t) - length)
    return gather(s, st, length, B_FACTOR, cal.profile, **_opts(mode, s, cal))


def crop(xb, train):
    """(B) 250 點 → 230 點：訓練時隨機位置（資料擴增），測試時取正中間（= 尖峰前 4 秒～後 7.5 秒）"""
    T = xb.shape[-1] - 2 * B_JIT_STEPS
    if not train:
        return xb[..., B_JIT_STEPS:B_JIT_STEPS + T]
    off = torch.randint(0, 2 * B_JIT_STEPS + 1, (xb.shape[0],), device=xb.device)
    idx = (off[:, None] + torch.arange(T, device=xb.device))[:, None, :].expand(-1, xb.shape[1], -1)
    return torch.gather(xb, 2, idx)


# ---------------- 模型 ----------------
def _block(cin, cout, k):
    return [nn.Conv1d(cin, cout, k, padding=k // 2), nn.BatchNorm1d(cout), nn.ReLU()]


class WindowCNN(nn.Module):
    """(A) 第一層 1×1 卷積 = 把 114 個子載波混成 ch 個「學出來的組合」，後面 3 層沿時間找動作的形狀。
    最後對時間取平均（整體狀態：姿勢、有沒有人）和最大值（有沒有突然的動作），接在一起再分類。"""

    def __init__(self, n_sc=114, ch=64, n_cls=5, drop=0.3):
        super().__init__()
        self.body = nn.Sequential(*_block(n_sc, ch, 1), *_block(ch, ch, 7), nn.MaxPool1d(2),
                                  *_block(ch, ch, 5), nn.MaxPool1d(2), *_block(ch, ch, 5))
        self.head = nn.Sequential(nn.Dropout(drop), nn.Linear(2 * ch, n_cls))

    def forward(self, x):
        h = self.body(x)
        return self.head(torch.cat([h.mean(-1), h.amax(-1)], dim=1))


class FallCNN(nn.Module):
    """(B) 和 (A) 一樣的骨架，但最後把時間分成 8 格（每格約 1.4 秒）保留「先後順序」：
    跌倒 = 前面平靜/走動 → 中間一陣大動作 → 後面躺著不動；全部平均起來就分不出先後了。"""

    def __init__(self, n_sc=114, ch=32, bins=8, drop=0.3):
        super().__init__()
        # 230 點 → 池化兩次剩 57 → 每 7 格平均 → 8 格。不用 AdaptiveAvgPool1d：MPS 要求長度整除，57/8 會報錯
        self.body = nn.Sequential(*_block(n_sc, ch, 1), *_block(ch, ch, 5), nn.MaxPool1d(2),
                                  *_block(ch, ch, 5), nn.MaxPool1d(2), *_block(ch, ch, 5),
                                  nn.AvgPool1d(7))
        self.head = nn.Sequential(nn.Flatten(), nn.Dropout(drop), nn.Linear(ch * bins, 1))

    def forward(self, x):
        return self.head(self.body(x)).squeeze(-1)


# ---------------- 訓練／預測 ----------------
HP = {"A": {"epochs": 30, "batch": 128, "lr": 2e-3, "wd": 1e-2},
      "B": {"epochs": 60, "batch": 64, "lr": 2e-3, "wd": 1e-2}}


def fit(kind, X, y, seed):
    """kind="A"：5 類，交叉熵 + 類別加權（類別越少權重越大）；kind="B"：二元，BCE + 正樣本加權。
    超參數事先固定（HP），不看測試資料調；epoch 數固定，不做 early stopping（沒有多的驗證資料）。"""
    hp = HP[kind]
    torch.manual_seed(seed)
    np.random.seed(seed)
    model = (WindowCNN(n_sc=X.shape[1]) if kind == "A" else FallCNN(n_sc=X.shape[1])).to(DEV)
    Xt = torch.from_numpy(X).to(DEV)
    if kind == "A":
        cnt = np.bincount(y, minlength=5).astype(np.float32)
        w = torch.tensor(len(y) / (5 * np.maximum(cnt, 1)), device=DEV)
        loss_fn = nn.CrossEntropyLoss(weight=w)
        yt = torch.from_numpy(y.astype(np.int64)).to(DEV)
    else:
        pos = max(float(np.sum(y == 1)), 1.0)
        loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((len(y) - pos) / pos, device=DEV))
        yt = torch.from_numpy(y.astype(np.float32)).to(DEV)
    steps = int(np.ceil(len(y) / hp["batch"]))
    opt = torch.optim.AdamW(model.parameters(), lr=hp["lr"], weight_decay=hp["wd"])
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=hp["lr"], total_steps=hp["epochs"] * steps)
    g = torch.Generator().manual_seed(seed)
    model.train()
    for _ in range(hp["epochs"]):
        perm = torch.randperm(len(y), generator=g).to(DEV)
        for b in range(steps):
            idx = perm[b * hp["batch"]:(b + 1) * hp["batch"]]
            if len(idx) < 2:
                continue
            xb = Xt[idx] if kind == "A" else crop(Xt[idx], train=True)
            loss = loss_fn(model(xb), yt[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
    model.eval()
    return model


@torch.no_grad()
def predict(models, X, kind, batch=512):
    """多個模型（不同亂數種子）取平均：A → (n, 5) 機率；B → (n,) 跌倒機率"""
    out = []
    for k in range(0, len(X), batch):
        xb = torch.from_numpy(X[k:k + batch]).to(DEV)
        if kind == "B":
            xb = crop(xb, train=False)
        ps = [torch.softmax(m(xb), 1) if kind == "A" else torch.sigmoid(m(xb)) for m in models]
        out.append(torch.stack(ps).mean(0).cpu().numpy())
    return np.concatenate(out) if out else np.zeros((0, 5) if kind == "A" else (0,), np.float32)


def fit_ensemble(kind, X, y, seeds):
    return [fit(kind, X, y, sd) for sd in seeds]
