"""
make_video.py — 初賽 demo 影片（2～3 分鐘）：說明卡 + 即時系統螢幕錄影 + 浴室手機畫面並排
用法（專案根目錄）：python docs/report/make_video.py
輸入（video/，不進 git）：
  螢幕錄影 2026-12-01 晚上9.19.43.mov   QuickTime，開始 21:19:43（檔案 creation_time）
  PXL_20261201_132512757.mp4            手機，開始 21:25:12.757（檔名）；直式
對時：手機第 14 秒倒下 = 21:25:27（即時系統的候選尖峰）、第 22 秒警報語音 = 21:25:35（即時系統的警報時刻）
輸出：video/demo_final.mp4（1920×1080、30 fps、H.264/AAC）
敘述原則：每段先說這段在看什麼，數字都附來源（progress.md／results/），限制照實寫，不誇大。
"""
import os
import subprocess

import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VID = os.path.join(ROOT, "video")
TMP = os.path.join(VID, "_build")
FIG = os.path.join(ROOT, "docs", "report")
FF = os.path.join(ROOT, ".env", "video", "bin", "ffmpeg")
SCREEN = os.path.join(VID, "螢幕錄影 2026-12-01 晚上9.19.43.mov")
PHONE = os.path.join(VID, "PXL_20261201_132512757.mp4")
SCREEN_T0 = 21 * 3600 + 19 * 60 + 43.0        # 螢幕錄影開始（當天秒數）
PHONE_T0 = 21 * 3600 + 25 * 60 + 12.757       # 手機錄影開始


def hms(h, m, s):
    return h * 3600 + m * 60 + s


W, H, FPS = 1920, 1080, 30
BG, FG, MUTED, ACCENT, OK = "#F6F5F1", "#1B1B1B", "#5A5A5A", "#B0302A", "#1E7A4F"
plt.rcParams["font.family"] = ["PingFang HK", "Heiti TC"]
# 螢幕錄影裡即時系統視窗的位置（2940×1912 錄影；去掉標題列與工具列）
CROP = "crop=2396:1604:202:120"
SCR_W, SCR_H = 1344, 900            # 縮放後
PH_W, PH_H = 506, 900               # 手機直式縮放後
X_PH, X_SCR, Y_TOP = 20, 556, 22


# ---------------- 畫卡片（matplotlib → PNG） ----------------
def canvas(alpha=False):
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
    if alpha:
        fig.patch.set_alpha(0)
    else:
        fig.patch.set_facecolor(BG)
    return fig


def save(fig, name):
    p = os.path.join(TMP, name)
    fig.savefig(p, dpi=100, transparent=fig.patch.get_alpha() == 0)
    plt.close(fig)
    return p


def text_block(fig, x, y, lines, size=30, gap=1.75, color=FG, width_px=None):
    """lines：字串或 (字串, 樣式 dict)。y 是第一行的上緣（0～1，從下往上）"""
    for ln in lines:
        kw = {}
        if isinstance(ln, tuple):
            ln, kw = ln
        s = kw.pop("size", size)
        fig.text(x, y, ln, fontsize=s, color=kw.pop("color", color), va="top", ha=kw.pop("ha", "left"), **kw)
        y -= s * gap / H * 1.39
    return y


def card_title():
    fig = canvas()
    text_block(fig, 0.5, 0.70, [("無鏡頭的浴室守護者", {"size": 64, "ha": "center", "weight": "bold"}),
                                ("以 WiFi CSI 與兩段式機器學習偵測長者跌倒", {"size": 40, "ha": "center"})], gap=1.9)
    text_block(fig, 0.5, 0.34, [("2026 全國 AI 專題創意競賽｜大會專題類 資電領域組", {"size": 28, "ha": "center", "color": MUTED}),
                                ("國立臺灣海洋大學 資訊工程學系", {"size": 28, "ha": "center", "color": MUTED})])
    return save(fig, "c01_title.png")


def card_image(name, title, bullets, img, img_box=(0.52, 0.10, 0.46, 0.76), note=None):
    fig = canvas()
    fig.text(0.04, 0.92, title, fontsize=44, weight="bold", color=FG, va="top")
    y = 0.80
    for b in bullets:
        y = text_block(fig, 0.04, y, ["・" + b[0]] + ["　" + s for s in b[1:]], size=25, gap=1.6)
        y -= 0.025
    if note:
        fig.text(0.04, 0.06, note, fontsize=20, color=MUTED, va="bottom")
    ax = fig.add_axes(img_box)
    ax.imshow(mpimg.imread(os.path.join(FIG, img)))
    ax.axis("off")
    return save(fig, name)


def card_results():
    fig = canvas()
    fig.text(0.04, 0.92, "期末考：模型凍結之後才錄製的資料", fontsize=44, weight="bold", color=FG, va="top")
    text_block(fig, 0.04, 0.81, ["訓練：S01＋S02（36 次跌倒）　測試：S03＋S03b（12 次跌倒、21 分鐘一般活動，2 位受試者）",
                                 "架構與門檻在看到測試資料之前就固定，測試資料只用一次"], size=26, color=MUTED, gap=1.6)
    cols = ["方法", "抓到的跌倒", "誤報（次／小時）", "F1"]
    rows = [["隨機森林（兩段式，最終版）", "7 / 12", "5.7", "0.67"],
            ["1D-CNN（兩段式）", "10 / 12", "90.9", "0.11"],
            ["規則（尖峰 → 不動）", "2 / 12", "5.7", "0.25"],
            ["即時系統重播同一份資料（隨機森林）", "6 / 12", "2.8", "0.63"]]
    xs = [0.06, 0.52, 0.68, 0.86]
    y = 0.64
    for x, c in zip(xs, cols):
        fig.text(x, y, c, fontsize=28, weight="bold", color=FG, va="center")
    fig.add_artist(plt.Line2D([0.05, 0.95], [y - 0.04, y - 0.04], color=FG, lw=2))
    for k, r in enumerate(rows):
        y -= 0.095
        col = ACCENT if k == 0 else FG
        for x, c in zip(xs, r):
            fig.text(x, y, c, fontsize=28, color=col, va="center", weight="bold" if k == 0 else "normal")
    fig.add_artist(plt.Line2D([0.05, 0.95], [y - 0.05, y - 0.05], color=FG, lw=1))
    text_block(fig, 0.04, 0.17, ["・1D-CNN 抓到較多跌倒，但誤報約為隨機森林的 16 倍；資料量少時過度擬合（訓練資料 AUC 1.000）",
                                 "・即時系統與離線評估使用同一套前處理與模型，同一候選的跌倒機率差異中位數 ≤ 0.003",
                                 "・測試只有 12 次跌倒，數字變動大；此結果代表目前的可行性，不代表實際長者的表現"],
               size=23, color=MUTED, gap=1.55)
    return save(fig, "c08_results.png")


def card_limits():
    fig = canvas()
    fig.text(0.04, 0.92, "限制與下一步", fontsize=44, weight="bold", color=FG, va="top")
    y = 0.80
    for b in [["本影片的跌倒依安全規範在軟墊上模擬。訓練資料的跌倒都是「站定 → 倒下 → 不動」，",
               "走動中跌倒、慢慢滑坐到地上目前抓不到。本次拍攝共 4 次嘗試，前 3 次未觸發：",
               "走動中倒下、分段倒下、USB 線被勾到使接收端重開；第 4 次依錄製流程，觸發警報。"],
              ["資料只來自同一間浴室、同一擺位、4 位受試者；換浴室或移動板子需要重新收資料。"],
              ["下一步：加入走動中跌倒與滑坐的資料、在真實使用情境長時間測試，",
               "並把每天的活動紀錄交給大型語言模型，寫成給家人的作息報告。"]]:
        y = text_block(fig, 0.05, y, ["・" + b[0]] + ["　" + s for s in b[1:]], size=29, gap=1.65)
        y -= 0.04
    return save(fig, "c09_limits.png")


def card_end():
    fig = canvas()
    text_block(fig, 0.5, 0.62, [("全程不擷取影像、不需要穿戴", {"size": 50, "ha": "center", "weight": "bold"}),
                                ("資料自行收集與標註，模型自行訓練", {"size": 34, "ha": "center", "color": MUTED}),
                                ("（影片中的手機畫面只為了拍攝示範，系統本身沒有鏡頭）", {"size": 26, "ha": "center", "color": MUTED})],
               gap=2.0)
    return save(fig, "c10_end.png")


def side_panel(name, step, title, lines, speed_note):
    """螢幕錄影段落左邊的說明欄（520 px 寬）"""
    fig = canvas()
    fig.text(0.02, 0.93, step, fontsize=26, color=MUTED, va="top")
    fig.text(0.02, 0.87, title, fontsize=40, weight="bold", color=FG, va="top")
    text_block(fig, 0.02, 0.76, lines, size=23, gap=1.6)
    fig.text(0.02, 0.06, speed_note, fontsize=22, color=ACCENT, va="bottom")
    return save(fig, name)


def caption(name, lines, color=FG):
    """並排段落下方的字幕（透明背景，只畫底部 150 px）"""
    fig = canvas(alpha=True)
    fig.add_artist(plt.Rectangle((0, 0), 1, 0.145, color=BG, transform=fig.transFigure))
    text_block(fig, 0.5, 0.128, [(ln, {"ha": "center"}) for ln in lines], size=30, gap=1.5, color=color)
    return save(fig, name)


def clock_label(name, text):
    fig = canvas(alpha=True)
    fig.text(X_SCR / W + 0.005, 1 - (Y_TOP + 8) / H, text, fontsize=22, color="white", va="top",
             bbox=dict(facecolor="#000000", alpha=0.55, edgecolor="none", pad=6))
    return save(fig, name)


# ---------------- ffmpeg ----------------
ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]


def run(args):
    subprocess.run([FF, "-v", "error", "-y"] + args, check=True)


def still(png, dur, out):
    run(["-loop", "1", "-t", f"{dur}", "-i", png, "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo",
         "-vf", f"scale={W}:{H},fps={FPS}", *ENC, "-shortest", out])
    return out


def screen_seg(t_from, t_to, speed, panel, out, overlays=()):
    """螢幕錄影 [t_from, t_to]（當天秒數）× speed，左邊放說明欄"""
    a, b = t_from - SCREEN_T0, t_to - SCREEN_T0
    dur = (b - a) / speed
    fc = (f"[1:v]trim=start={a}:end={b},setpts=(PTS-STARTPTS)/{speed},{CROP},scale={SCR_W}:{SCR_H},fps={FPS}[s];"
          f"[0:v][s]overlay={X_SCR}:{Y_TOP}[v0]")
    ins = ["-loop", "1", "-t", f"{dur}", "-i", panel, "-i", SCREEN]
    last = "v0"
    for k, (png, t0, t1) in enumerate(overlays):
        ins += ["-loop", "1", "-t", f"{dur}", "-i", png]
        fc += f";[{last}][{k + 2}:v]overlay=0:0:enable='between(t,{t0},{t1})'[v{k + 1}]"
        last = f"v{k + 1}"
    run(ins + ["-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo",
               "-filter_complex", fc, "-map", f"[{last}]", "-map", f"{len(overlays) + 2}:a", *ENC, "-t", f"{dur}", out])
    return out, dur


def side_by_side(t_from, t_to, out, captions, clock_png, audio_win):
    """手機（左、直式）＋螢幕（右），原速；captions：[(png, 開始秒, 結束秒)]（相對這段）"""
    dur = t_to - t_from
    pa, sa = t_from - PHONE_T0, t_from - SCREEN_T0
    bg = os.path.join(TMP, "bg.png")
    fig = canvas()
    save(fig, "bg.png")
    ins = ["-loop", "1", "-t", f"{dur}", "-i", bg,
           "-ss", f"{pa}", "-t", f"{dur}", "-i", PHONE,
           "-ss", f"{sa}", "-t", f"{dur}", "-i", SCREEN,
           "-loop", "1", "-t", f"{dur}", "-i", clock_png]
    fc = (f"[1:v]setpts=PTS-STARTPTS,scale={PH_W}:{PH_H},fps={FPS}[p];"
          f"[2:v]setpts=PTS-STARTPTS,{CROP},scale={SCR_W}:{SCR_H},fps={FPS}[s];"
          f"[0:v][p]overlay={X_PH}:{Y_TOP}[a];[a][s]overlay={X_SCR}:{Y_TOP}[b];[b][3:v]overlay=0:0[v0]")
    last = "v0"
    for k, (png, t0, t1) in enumerate(captions):
        ins += ["-loop", "1", "-t", f"{dur}", "-i", png]
        fc += f";[{last}][{k + 4}:v]overlay=0:0:enable='between(t,{t0},{t1})'[v{k + 1}]"
        last = f"v{k + 1}"
    # 聲音：只留警報語音那幾秒（其餘靜音，避免收到旁人的談話）
    w0, w1 = audio_win
    fc += (f";[1:a]asetpts=PTS-STARTPTS,volume='if(between(t,{w0},{w1}),1.6,0)':eval=frame,"
           f"afade=t=in:st={w0}:d=0.2,aresample=48000[au]")
    run(ins + ["-filter_complex", fc, "-map", f"[{last}]", "-map", "[au]", *ENC, "-t", f"{dur}", out])
    return out, dur


def main():
    os.makedirs(TMP, exist_ok=True)
    parts = []
    parts.append(still(card_title(), 7, os.path.join(TMP, "p01.mp4")))
    parts.append(still(card_image(
        "c02_method.png", "問題與方法",
        [["浴室濕滑，是長者跌倒的高風險場所；", "但浴室不宜裝鏡頭，", "穿戴裝置洗澡時也常被取下"],
         ["用兩片 ESP32-S3 收發 WiFi，", "讀取通道狀態資訊（CSI）：", "114 個子載波、每秒約 90 筆"],
         ["人在浴室裡動，訊號反射路徑跟著改變；", "系統只從 CSI 判斷是否跌倒，", "全程不擷取影像"]],
        "fig_architecture.png"), 16, os.path.join(TMP, "p02.mp4")))
    parts.append(still(card_image(
        "c03_layout.png", "實驗場域與資料",
        [["發射端 A 在淋浴區角落、", "接收端 B 在門邊，高 60 cm，", "連線斜穿乾濕兩區"],
         ["收資料期間板子位置以膠帶固定；", "S02 起每次錄製前比對空浴室的", "訊號形狀（相關 ≥ 0.95）"],
         ["4 位受試者、4 段錄製、48 次模擬跌倒，", "依語音口令的時間表自行標註；", "另含快速坐下、蹲下等困難動作"]],
        "fig_bath_layout_nb.png"), 12, os.path.join(TMP, "p03.mp4")))

    p, _ = screen_seg(hms(21, 23, 30), hms(21, 24, 30), 6.0, side_panel(
        "c04_panel.png", "即時系統 ①", "啟動校正",
        ["浴室沒人時啟動，", "前 60 秒記錄空浴室訊號，", "取最安靜的 20 秒當基準。", "",
         "之後的動作指數都以", "這個基準的倍數表示。"],
        "螢幕錄影實際畫面｜6 倍速"), os.path.join(TMP, "p04.mp4"))
    parts.append(p)
    p, _ = screen_seg(hms(21, 24, 30), hms(21, 25, 13), 2.0, side_panel(
        "c05_panel.png", "即時系統 ②", "一般活動",
        ["組員進入浴室走動。", "上圖：子載波和空浴室的差異", "下圖：動作指數", "超過虛線的尖峰成為「候選」，", "交給模型判斷。", "",
         ("綠點 = 判定不是跌倒", {"color": OK, "weight": "bold"}), "",
         "本次執行共 22 個非跌倒候選，", "跌倒機率都 ≤ 0.35", "（門檻 0.40），沒有誤報。"],
        "螢幕錄影實際畫面｜2 倍速"), os.path.join(TMP, "p05.mp4"))
    parts.append(p)

    caps = [(caption("cap1.png", ["左：浴室（手機僅為拍攝示範）　右：即時系統畫面　｜　原速、兩邊時間已對齊",
                                  "受試者站在軟墊旁，先保持不動"]), 0, 13.6),
            (caption("cap2.png", ["21:25:27　依安全規範在軟墊上模擬跌倒", "動作指數出現尖峰 → 成為候選，系統再觀察倒下後 7.5 秒"]), 13.6, 22.0),
            (caption("cap3.png", ["21:25:35　發出跌倒警報（倒下後 8 秒）：畫面變紅、語音提示", "隨機森林判斷跌倒機率 0.69（門檻 0.40）；紅點 = 觸發警報的候選"],
                     color=ACCENT), 22.0, 99)]
    p, _ = side_by_side(hms(21, 25, 13), hms(21, 25, 45), os.path.join(TMP, "p06.mp4"), caps,
                        clock_label("clock.png", "即時系統螢幕錄影 21:25:13 起"), audio_win=(21.6, 25.5))
    parts.append(p)

    parts.append(still(card_image(
        "c07_why.png", "為什麼要兩段式",
        [["跌倒和快速坐下在倒下瞬間很像：", "尖峰中位數 13.6 倍 vs 18.4 倍", "（S01＋S02）"],
         ["差別在之後：尖峰後 2.5～7.5 秒", "平均動作指數：跌倒 1.00 倍（躺著", "不動）、快速坐下 3.55 倍"],
         ["第一段用尖峰找候選；第二段用", "33 個特徵（尖峰前後、子載波形狀）", "交給隨機森林判斷"]],
        "fig_fall_vs_sitfast.png"), 16, os.path.join(TMP, "p07.mp4")))
    parts.append(still(card_results(), 20, os.path.join(TMP, "p08.mp4")))
    parts.append(still(card_limits(), 17, os.path.join(TMP, "p09.mp4")))
    parts.append(still(card_end(), 6, os.path.join(TMP, "p10.mp4")))

    lst = os.path.join(TMP, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    out = os.path.join(VID, "demo_final.mp4")
    run(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out])
    print("輸出：", os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()
