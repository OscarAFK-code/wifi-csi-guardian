"""
make_video_finals.py — 決賽 demo 影片（12/16 浴室實機錄製）
用法（專案根目錄）：python docs/report/make_video_finals.py
輸入（video/，不進 git）：
  螢幕錄影 2026-12-16 晚上9.48.15.mov   第一段：啟動、校正（21:48:15 起，77.8 秒）
  螢幕錄影 2026-12-16 晚上9.49.49.mov   第二段：偵測中、跌倒、警報、儀表板（21:49:49 起，69.3 秒）
  phone_20261216.mp4                     浴室手機（直式，118.2 秒）
對時：手機落地聲（手機第 64.8 秒）＝第二段螢幕錄影的麥克風第 23.5 秒 → 手機比第二段早 41.3 秒開始
     （和手機檔案的 creation_time〔錄影結束 21:51:06〕減掉長度的結果差 0.1 秒）
     警報語音在第二段第 30.2 秒（21:50:19，Discord 推播時間也是 21:50:19）；events.db：fall_alert 21:50:11、信心 0.50
輸出：video/demo_finals.mp4（1920×1080、30 fps、H.264/AAC）
卡片樣式與 ffmpeg 參數沿用 make_video.py（初賽版）。數字只用 docs/finals/pitch.md 第 6 節的數字。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import make_video as mv  # noqa: E402

plt = mv.plt
ROOT, VID, FF = mv.ROOT, mv.VID, mv.FF
mv.TMP = TMP = os.path.join(VID, "_build_finals")
W, H, FPS = mv.W, mv.H, mv.FPS
FG, MUTED, ACCENT, OK = mv.FG, mv.MUTED, mv.ACCENT, mv.OK

SCR1 = os.path.join(VID, "螢幕錄影 2026-12-16 晚上9.48.15.mov")
SCR2 = os.path.join(VID, "螢幕錄影 2026-12-16 晚上9.49.49.mov")
PHONE = os.path.join(VID, "phone_20261216.mp4")
PH_OFF = 41.3                     # 手機秒數 = 第二段螢幕秒數 + 41.3

# 螢幕錄影 2940×1912：去掉最上面的選單列，保留瀏覽器（左）和 Discord（右）
CROP = "crop=2940:1836:0:76"
SCR_W, SCR_H = 1344, 840
PH_W, PH_H = 506, 900
X_PH, X_SCR, Y_TOP, Y_SCR = 20, 556, 22, 52


def card_title():
    fig = mv.canvas()
    mv.text_block(fig, 0.5, 0.70, [("無鏡頭的浴室守護者", {"size": 64, "ha": "center", "weight": "bold"}),
                                   ("決賽展示：浴室實機跌倒偵測＋家屬儀表板", {"size": 40, "ha": "center"})], gap=1.9)
    mv.text_block(fig, 0.5, 0.34, [("2026/12/16 在實驗浴室錄製｜螢幕錄影與浴室畫面時間已對齊，只剪掉等待時間",
                                    {"size": 26, "ha": "center", "color": MUTED}),
                                   ("2026 全國 AI 專題創意競賽｜大會專題類 資電領域組", {"size": 26, "ha": "center", "color": MUTED})])
    return mv.save(fig, "f01_title.png")


def card_method():
    return mv.card_image(
        "f02_method.png", "怎麼做到不用鏡頭",
        [["兩片 ESP32-S3：A 一直送 WiFi 封包，", "B 讀出通道狀態資訊（CSI）：", "114 個子載波、每秒約 90 筆"],
         ["人一動，WiFi 的反射路徑就改變；", "先抓「動作尖峰」，再看倒下後 7.5 秒", "有沒有躺著不動（兩段式）"],
         ["由隨機森林判斷是不是跌倒；", "確認後家人手機收到推播。", "全程不擷取任何影像"]],
        "fig_architecture.png")


def card_results():
    fig = mv.canvas()
    fig.text(0.04, 0.92, "成績：模型凍結之後才錄的期末測試（浴室）", fontsize=44, weight="bold", color=FG, va="top")
    mv.text_block(fig, 0.04, 0.81, ["資料自己收：4 位受試者、48 次模擬跌倒，另含快速坐下、蹲下等容易誤判的動作",
                                    "影片中用的就是這個凍結的模型（儀表板「實機：浴室模式（凍結模型）」）"], size=26, color=MUTED, gap=1.6)
    cols = ["方法", "抓到的跌倒", "誤報（次／小時）", "F1"]
    rows = [["隨機森林（兩段式，最終版）", "7 / 12", "5.7", "0.67"],
            ["1D-CNN（兩段式）", "10 / 12", "90.9", "0.11"],
            ["規則（尖峰 → 不動）", "2 / 12", "5.7", "0.25"]]
    xs = [0.06, 0.52, 0.68, 0.86]
    y = 0.62
    for x, c in zip(xs, cols):
        fig.text(x, y, c, fontsize=28, weight="bold", color=FG, va="center")
    fig.add_artist(plt.Line2D([0.05, 0.95], [y - 0.04, y - 0.04], color=FG, lw=2))
    for k, r in enumerate(rows):
        y -= 0.095
        col = ACCENT if k == 0 else FG
        for x, c in zip(xs, r):
            fig.text(x, y, c, fontsize=28, color=col, va="center", weight="bold" if k == 0 else "normal")
    fig.add_artist(plt.Line2D([0.05, 0.95], [y - 0.05, y - 0.05], color=FG, lw=1))
    mv.text_block(fig, 0.04, 0.24, ["・照平常的樣子使用浴室 44 分鐘（含洗手台開水）：誤報 0 次",
                                    "・1D-CNN 抓到較多跌倒，但誤報約為隨機森林的 16 倍",
                                    "・測試只有 12 次跌倒，數字變動大；代表目前的可行性，不代表實際長者的表現"],
                  size=24, color=MUTED, gap=1.55)
    return mv.save(fig, "f07_results.png")


def card_limits():
    fig = mv.canvas()
    fig.text(0.04, 0.92, "限制", fontsize=44, weight="bold", color=FG, va="top")
    y = 0.80
    for b in [["影片中的跌倒是模擬的（慢慢跪倒、之後趴著不動）；訓練資料的跌倒都是「站定 → 倒下 → 不動」，",
               "走動中跌倒、慢慢滑坐到地上比較難抓。"],
              ["資料只來自同一間浴室、同一個擺位；換浴室或移動板子需要重新收資料。"],
              ["坐馬桶時人會擋住訊號，系統會說「看不清楚」（日常使用測試中坐馬桶 68% 的時間無法判定）。"],
              ["沒有警報不等於沒有跌倒；系統用來提醒家人，不取代緊急救援。"]]:
        y = mv.text_block(fig, 0.05, y, ["・" + b[0]] + ["　" + s for s in b[1:]], size=28, gap=1.65)
        y -= 0.04
    return mv.save(fig, "f08_limits.png")


def card_end():
    fig = mv.canvas()
    mv.text_block(fig, 0.5, 0.62, [("全程不擷取影像、不需要穿戴", {"size": 50, "ha": "center", "weight": "bold"}),
                                   ("資料自行收集與標註，模型自行訓練", {"size": 34, "ha": "center", "color": MUTED}),
                                   ("（影片中的手機畫面只為了拍攝示範，系統本身沒有鏡頭）", {"size": 26, "ha": "center", "color": MUTED})],
                  gap=2.0)
    return mv.save(fig, "f09_end.png")


def bg():
    return mv.save(mv.canvas(), "bg.png")


def screen_seg(src, a, b, speed, panel, out, audio=False):
    """螢幕錄影 src 的 [a, b] 秒 × speed，左邊放說明欄"""
    dur = (b - a) / speed
    fc = (f"[1:v]trim=start={a}:end={b},setpts=(PTS-STARTPTS)/{speed},{CROP},scale={SCR_W}:{SCR_H},fps={FPS}[s];"
          f"[0:v][s]overlay={X_SCR}:{Y_SCR}[v]")
    ins = ["-loop", "1", "-t", f"{dur}", "-i", panel, "-i", src]
    if audio and speed == 1:
        fc += f";[1:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,volume=1.5,aresample=48000[au]"
        amap = "[au]"
    else:
        ins += ["-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo"]
        amap = "2:a"
    mv.run(ins + ["-filter_complex", fc, "-map", "[v]", "-map", amap, *mv.ENC, "-t", f"{dur}", out])
    return out


def side_by_side(a, b, out, captions, clock_png):
    """手機（左、直式）＋第二段螢幕錄影（右），原速；聲音用 Mac 的麥克風（錄到警報語音）"""
    dur = b - a
    ins = ["-loop", "1", "-t", f"{dur}", "-i", bg(),
           "-ss", f"{a + PH_OFF}", "-t", f"{dur}", "-i", PHONE,
           "-ss", f"{a}", "-t", f"{dur}", "-i", SCR2,
           "-loop", "1", "-t", f"{dur}", "-i", clock_png]
    fc = (f"[1:v]setpts=PTS-STARTPTS,scale={PH_W}:{PH_H},fps={FPS}[p];"
          f"[2:v]setpts=PTS-STARTPTS,{CROP},scale={SCR_W}:{SCR_H},fps={FPS}[s];"
          f"[0:v][p]overlay={X_PH}:{Y_TOP}[x];[x][s]overlay={X_SCR}:{Y_TOP}[y];[y][3:v]overlay=0:0[v0]")
    last = "v0"
    for k, (png, t0, t1) in enumerate(captions):
        ins += ["-loop", "1", "-t", f"{dur}", "-i", png]
        fc += f";[{last}][{k + 4}:v]overlay=0:0:enable='between(t,{t0},{t1})'[v{k + 1}]"
        last = f"v{k + 1}"
    fc += ";[2:a]asetpts=PTS-STARTPTS,volume=1.6,aresample=48000[au]"
    mv.run(ins + ["-filter_complex", fc, "-map", f"[{last}]", "-map", "[au]", *mv.ENC, "-t", f"{dur}", out])
    return out


def clock_label(name, text):
    fig = mv.canvas(alpha=True)
    fig.text(X_SCR / W + 0.005, 1 - (Y_TOP + 8) / H, text, fontsize=22, color="white", va="top",
             bbox=dict(facecolor="#000000", alpha=0.55, edgecolor="none", pad=6))
    return mv.save(fig, name)


def main():
    os.makedirs(TMP, exist_ok=True)
    P = lambda n: os.path.join(TMP, n)  # noqa: E731
    parts = [mv.still(card_title(), 6, P("p01.mp4")),
             mv.still(card_method(), 13, P("p02.mp4"))]

    parts.append(screen_seg(SCR1, 0, 11, 2.0, mv.side_panel(
        "f03_panel.png", "① 開始", "按「開始偵測」",
        ["儀表板的「即時偵測」分頁：", "選「實機：浴室模式（凍結模型）」", "→ 按「開始偵測」。", "",
         "偵測在背景另一個程式執行，", "網頁卡住也不會漏掉警報。"],
        "螢幕錄影實際畫面｜2 倍速"), P("p03.mp4")))
    parts.append(screen_seg(SCR1, 11, 77.5, 6.0, mv.side_panel(
        "f04_panel.png", "② 校正", "空浴室校正 60 秒",
        ["前 60 秒記錄空浴室的訊號，", "當作「沒人」的基準。", "",
         "之後的動作指數都是", "這個基準的倍數；", "超過 3.5 倍的尖峰才交給模型判斷。"],
        "螢幕錄影實際畫面｜6 倍速"), P("p04.mp4")))

    caps = [(mv.caption("fc1.png", ["左：浴室（手機僅為拍攝示範）　右：儀表板「即時偵測」＋ Discord　｜　原速、兩邊時間已對齊",
                                    "校正完成，受試者進入浴室：熱圖與動作指數跟著變化"]), 0, 14),
            (mv.caption("fc2.png", ["受試者站在洗手台前", "每個超過門檻的尖峰都交給模型判斷：空心圓點 = 判斷過、不是跌倒"]), 14, 23.3),
            (mv.caption("fc3.png", ["21:50:12　模擬跌倒（慢慢跪倒、趴著不動）", "動作指數出現尖峰 → 系統再觀察倒下後 7.5 秒，看有沒有躺著不動"]), 23.3, 30.2),
            (mv.caption("fc4.png", ["21:50:19　跌倒警報（倒下後約 7 秒）：畫面轉紅、語音提示、Discord 推播給家人",
                                    "隨機森林判斷跌倒機率 0.50（門檻 0.40）；紅點 = 觸發警報的候選"], color=ACCENT), 30.2, 99)]
    parts.append(side_by_side(0, 40, P("p05.mp4"), caps, clock_label("clock.png", "螢幕錄影 21:49:49 起")))

    parts.append(screen_seg(SCR2, 40, 63, 1.5, mv.side_panel(
        "f06_panel.png", "③ 家屬儀表板", "家人看得到什麼",
        ["作息報告：今天進出浴室幾次、", "待多久、和平常比有沒有不同。", "",
         "一週紀錄：每小時在浴室的時間。", "",
         "跌倒警報：每一次警報都可以回報", "「是跌倒」或「是誤報」，", "用來檢討誤報。", "",
         ("今天的紀錄包含當晚幾次測試", {"color": MUTED})],
        "螢幕錄影實際畫面｜1.5 倍速"), P("p06.mp4")))

    parts.append(mv.still(card_results(), 16, P("p07.mp4")))
    parts.append(mv.still(card_limits(), 14, P("p08.mp4")))
    parts.append(mv.still(card_end(), 5, P("p09.mp4")))

    lst = P("list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    out = os.path.join(VID, "demo_finals.mp4")
    mv.run(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out])
    print("輸出：", os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()
