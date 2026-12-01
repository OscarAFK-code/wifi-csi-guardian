"""
report_figs.py — 報告用的圖（說明書、簡報）
用法：python ml/report_figs.py        → docs/report/fig_*.png
  fig_architecture.png      系統架構
  fig_bath_layout_nb.png    新浴室擺位示意圖（非比例）
  fig_fall_vs_sitfast.png   核心觀念：跌倒和快速坐下「尖峰一樣高」，差在之後有沒有躺著不動
"""
import os

import numpy as np

from candidates import K_CAND, POST, PRE
from dataset import ROOT, calibration, load_session, mi_track

SMOOTH = 10
OUT = os.path.join(ROOT, "docs", "report")


def setup():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang TC", "Heiti TC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def box(ax, x, y, w, h, title, body="", color="#2a9d8f", dashed=False):
    from matplotlib.patches import FancyBboxPatch
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=color + ("22" if not dashed else "10"), ec=color, lw=1.6,
                                ls="--" if dashed else "-"))
    ax.text(x + w / 2, y + h - 0.16, title, ha="center", va="top", fontsize=10.5, weight="bold")
    if body:
        ax.text(x + w / 2, y + h - 0.48, body, ha="center", va="top", fontsize=8.3, linespacing=1.45)


def arrow(ax, x0, y0, x1, y1, text="", color="#333"):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="-|>", color=color, lw=1.4))
    if text:
        ax.text((x0 + x1) / 2, (y0 + y1) / 2 + 0.1, text, ha="center", va="bottom", fontsize=8, color="#555")


def fig_architecture(plt):
    fig, ax = plt.subplots(figsize=(13, 7.2))
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 7.4)
    ax.axis("off")
    hw, sw, out = "#e76f51", "#2a9d8f", "#264653"
    # 第 1 列：硬體
    ax.text(0.2, 7.15, "① 感測（浴室內，不裝鏡頭）", fontsize=11, weight="bold", color=hw)
    box(ax, 0.3, 5.3, 3.2, 1.6, "A 發射端 ESP32-S3", "csi_send（官方範例）\nESP-NOW 廣播 約 91 筆/秒\n頻道 11、HT40", hw)
    box(ax, 5.0, 5.3, 3.6, 1.6, "B 接收端 ESP32-S3", "自製韌體 csi_recv_custom\n鎖定增益、輸出原始 int8\n只輸出 HT-LTF（128 子載波）", hw)
    arrow(ax, 3.5, 6.1, 5.0, 6.1, "WiFi 訊號穿過浴室\n人的動作改變多路徑")
    box(ax, 10.0, 5.3, 2.7, 1.6, "Mac（浴室外）", "USB 序列埠 1.5 Mbaud\n約 89 筆/秒、遺失約 2%", out)
    arrow(ax, 8.6, 6.1, 10.0, 6.1, "USB 延長線")
    # 第 2 列：前處理
    ax.text(0.2, 4.75, "② 前處理（訓練與即時推論共用同一份程式）", fontsize=11, weight="bold", color=sw)
    box(ax, 0.3, 3.2, 12.4, 1.3, "CSI → 114 個有效子載波 × 100 Hz",
        "振幅 → 每封包正規化（消除接收端增益跳檔）→ 依 B 的時間戳內插成 100 Hz → 因果平滑 0.1 秒\n"
        "→ 動作指數（0.5 秒內子載波變化量）；校正 = 開頭沒人時最安靜的 20 秒（形狀＋動作指數基準）", sw)
    arrow(ax, 11.35, 5.3, 11.35, 4.5)
    # 第 3 列：兩個任務
    ax.text(0.2, 2.75, "③ AI 模型與輸出", fontsize=11, weight="bold", color=out)
    box(ax, 0.3, 0.9, 2.9, 1.65, "跌倒候選", f"動作指數尖峰\n≥ 校正值 {K_CAND} 倍", out)
    box(ax, 3.7, 0.9, 3.1, 1.65, "Random Forest 確認", "看尖峰前 4 秒、附近、\n後 2.5～7.5 秒共 33 個特徵\n「倒下 → 躺著不動」", out)
    box(ax, 7.3, 0.9, 2.3, 1.65, "跌倒警報", "Telegram／LINE\n傳給家人\n（開發中）", out, dashed=True)
    arrow(ax, 3.2, 1.72, 3.7, 1.72)
    arrow(ax, 6.8, 1.72, 7.3, 1.72)
    box(ax, 10.0, 1.65, 2.7, 0.95, "活動狀態 RF（5 類）", "沒人／活動／靜止／跌倒／躺地", out)
    box(ax, 10.0, 0.25, 2.7, 1.15, "作息紀錄 → LLM 報告", "給家人的每日摘要\n儀表板（規劃中）", out, dashed=True)
    arrow(ax, 11.35, 1.65, 11.35, 1.4)
    arrow(ax, 1.75, 3.2, 1.75, 2.55)
    arrow(ax, 11.35, 3.2, 11.35, 2.6)
    ax.text(0.3, 0.35, "對照組：規則版（動作指數門檻）、1D-CNN（同樣兩個任務）｜虛線 = 尚未完成", fontsize=8.5, color="#666")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_architecture.png"), dpi=150)
    plt.close(fig)


def fig_bath_layout(plt):
    from matplotlib.patches import Circle, Rectangle
    fig, ax = plt.subplots(figsize=(9, 5.6))
    W, H = 3.2, 1.9
    ax.add_patch(Rectangle((0, 0), W, H, fc="#f8f9fa", ec="#222", lw=2.5))
    ax.add_patch(Rectangle((0, 0), 1.2, H, fc="#a8dadc55", ec="none"))              # 淋浴區
    ax.plot([1.2, 1.2], [0.05, H - 0.05], color="#457b9d", lw=4, alpha=0.7)          # 壓克力門
    ax.text(1.25, 0.95, "壓克力\n乾濕分離門\n（固定）", fontsize=8.5, color="#457b9d", va="center")
    ax.text(0.6, 0.15, "淋浴區（濕區）", ha="center", fontsize=10, color="#1d3557")
    ax.text(2.3, 0.15, "乾區", ha="center", fontsize=10, color="#555")
    ax.add_patch(Circle((0.4, H - 0.12), 0.07, fc="#adb5bd", ec="#495057"))
    ax.text(0.4, H - 0.28, "蓮蓬頭", ha="center", fontsize=8)
    ax.add_patch(Rectangle((1.6, H - 0.38), 0.55, 0.36, fc="#dee2e6", ec="#495057"))
    ax.text(1.875, H - 0.2, "洗手台", ha="center", va="center", fontsize=8.5)
    ax.add_patch(Rectangle((2.4, H - 0.5), 0.4, 0.48, fc="#dee2e6", ec="#495057"))
    ax.text(2.6, H - 0.26, "馬桶", ha="center", va="center", fontsize=8.5)
    ax.plot([2.45, 3.1], [0, 0], color="#f8f9fa", lw=5)                              # 門的開口
    ax.text(2.78, -0.12, "門", ha="center", fontsize=10)
    A, B = (0.12, H - 0.12), (W - 0.12, 0.45)
    ax.plot(*zip(A, B), color="#e76f51", lw=1.5, ls="--")
    for p, name, d in ((A, "A 發射端", (0.02, -0.42)), (B, "B 接收端", (-0.62, 0.08))):
        ax.add_patch(Rectangle((p[0] - 0.06, p[1] - 0.06), 0.12, 0.12, fc="#e76f51", ec="#222"))
        ax.text(p[0] + d[0], p[1] + d[1], name + "\n高 60 cm", fontsize=9, weight="bold", color="#9d0208")
    for c in ((0.9, 1.38), (1.95, 0.95)):                                            # 軟墊（在連線上）
        ax.add_patch(Rectangle((c[0] - 0.28, c[1] - 0.17), 0.56, 0.34, fc="#ffd16655", ec="#e9c46a", lw=1.2))
        ax.text(c[0], c[1] - 0.1, "軟墊", ha="center", va="center", fontsize=8)
    ax.annotate("USB 延長線 → 門外的 Mac\n（固定位置，人也在門外等）", xy=(B[0], B[1] - 0.06), xytext=(W + 0.08, -0.35),
                fontsize=8.5, arrowprops=dict(arrowstyle="-", color="#555", lw=1), annotation_clip=False)
    ax.text(1.6, H + 0.1, "A–B 連線對角斜穿淋浴區與乾區的空地", ha="center", fontsize=9, color="#e76f51")
    ax.set_xlim(-0.2, W + 0.9)
    ax.set_ylim(-0.5, H + 0.3)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("新浴室擺位示意圖（非比例；收資料期間板子、門、軟墊位置固定並貼膠帶標記）", fontsize=10.5)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_bath_layout_nb.png"), dpi=150)
    plt.close(fig)


def aligned_curves(s, tm, mi, base, centers, rng=(-5.0, 10.0), step=0.1):
    grid = np.arange(rng[0], rng[1] + 1e-9, step)
    out = []
    for c in centers:
        m = (tm >= c + rng[0] - 0.2) & (tm <= c + rng[1] + 0.2)
        if m.sum() > 10:
            out.append(np.interp(c + grid, tm[m], mi[m]) / base)
    return grid, np.array(out)


def fig_fall_vs_sitfast(plt):
    falls, sits = [], []
    example = None
    for name in ("S01", "S02"):
        s = load_session(name, smooth=SMOOTH)
        cal = calibration(s)
        tm, mi = mi_track(s)
        fc = [f["peak"] for f in s.falls if not f["weak"]]
        sc = []
        for r in s.rows:
            if r["detail"] == "sit_fast" and not r["bad"]:
                m = (tm >= r["t_start"]) & (tm <= r["t_end"])
                if m.any():
                    sc.append(float(tm[m][np.argmax(mi[m])]))
        g, a = aligned_curves(s, tm, mi, cal.mi, fc)
        _, b = aligned_curves(s, tm, mi, cal.mi, sc)
        falls.append(a); sits.append(b)
        if name == "S01":
            best = max((f for f in s.falls if not f["weak"]), key=lambda f: f["zone"] == "shower")
            example = (s, cal, tm, mi, best)
    falls, sits = np.vstack(falls), np.vstack(sits)

    fig, axes = plt.subplots(1, 2, figsize=(14, 4.8), gridspec_kw={"width_ratios": [1, 1.15]})
    s, cal, tm, mi, f = example
    ax = axes[0]
    k = (s.t >= f["peak"] - 5) & (s.t <= f["peak"] + 10)
    img = (s.x[k] - cal.profile).T
    v = np.percentile(np.abs(img), 98)
    ax.imshow(img, aspect="auto", origin="lower", cmap="RdBu_r", vmin=-v, vmax=v,
              extent=[-5, 10, 0, img.shape[0]])
    ax.set_xlabel("秒（0 = 倒下的尖峰）")
    ax.set_ylabel("子載波（114 個）")
    ax2 = ax.twinx()
    m = (tm >= f["peak"] - 5) & (tm <= f["peak"] + 10)
    ax2.plot(tm[m] - f["peak"], mi[m] / cal.mi, color="k", lw=1.4)
    ax2.set_ylabel("動作指數 ÷ 沒人時（黑線）")
    ax2.set_yscale("log")
    ax.set_title(f"一次跌倒的 CSI（{f['subject']}、{f['detail']}）：顏色 = 和空浴室的差異", fontsize=10)

    ax = axes[1]
    for arr, col, lab in ((falls, "#e76f51", f"跌倒（清楚的 {len(falls)} 次）"),
                          (sits, "#457b9d", f"快速坐下（{len(sits)} 次）")):
        med = np.median(arr, axis=0)
        q1, q3 = np.percentile(arr, [25, 75], axis=0)
        ax.plot(g, med, color=col, lw=2, label=lab + "：中位數")
        ax.fill_between(g, q1, q3, color=col, alpha=0.18)
    ax.axvspan(*PRE, color="#adb5bd", alpha=0.18)
    ax.axvspan(*POST, color="#2a9d8f", alpha=0.15)
    ax.text(np.mean(PRE), 0.32, "尖峰前\n（原本在做什麼）", ha="center", fontsize=8.5)
    ax.text(np.mean(POST), 0.32, "尖峰後 2.5～7.5 秒\n（有沒有躺著不動）", ha="center", fontsize=8.5, color="#1b6b61")
    ax.axhline(1, color="k", lw=0.8)
    ax.axhline(K_CAND, color="#e76f51", ls=":", lw=1)
    ax.text(9.9, K_CAND * 1.05, f"候選門檻 {K_CAND} 倍", ha="right", fontsize=8, color="#e76f51")
    ax.set_yscale("log")
    ax.set_ylim(0.25, 30)
    ax.set_xlabel("秒（0 = 動作指數尖峰）")
    ax.set_ylabel("動作指數 ÷ 沒人時")
    ax.set_title("跌倒 vs 快速坐下（S01+S02）：尖峰差不多高（快速坐下甚至更高），差在「之後」", fontsize=10)
    ax.legend(fontsize=8.5, loc="upper right")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_fall_vs_sitfast.png"), dpi=150)
    plt.close(fig)
    pk = lambda a: np.median(a[:, np.abs(g) <= 0.5].max(axis=1))
    post = lambda a: np.median(a[:, (g >= POST[0]) & (g <= POST[1])].mean(axis=1))
    print(f"   尖峰中位數：跌倒 {pk(falls):.1f} 倍、快速坐下 {pk(sits):.1f} 倍｜"
          f"尖峰後 2.5～7.5 秒平均：跌倒 {post(falls):.2f} 倍、快速坐下 {post(sits):.2f} 倍")


def main():
    os.makedirs(OUT, exist_ok=True)
    plt = setup()
    fig_architecture(plt)
    fig_bath_layout(plt)
    fig_fall_vs_sitfast(plt)
    print("圖存到 docs/report/：", sorted(f for f in os.listdir(OUT) if f.endswith(".png")))


if __name__ == "__main__":
    main()
