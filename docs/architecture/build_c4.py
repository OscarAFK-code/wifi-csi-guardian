"""
build_c4.py — 產生 C4 圖（W5）：c4_context.svg（Level 1 系統情境）、c4_container.svg（Level 2 容器）
用法：/usr/bin/python3 -E docs/architecture/build_c4.py   （只用標準函式庫）
圖例：實線＝已完成、虛線＝規劃中；藍底＝已實作、白底＝規劃中；「待驗收」＝程式完成、待實機驗收
字級：最小字 26 px（寬 1400 的畫布）。放上 A1 海報時寬度 ≥ 46 cm，最小字就 ≥ 24 pt
改圖只改這支程式，不要手改 svg。
"""
import os
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = "'PingFang TC','Noto Sans TC','Microsoft JhengHei',sans-serif"
NAVY, TEAL, TEAL_L, AMBER, GRAY, RED = "#14213d", "#1d7874", "#dcefec", "#b7791f", "#5c6672", "#c8553d"


class SVG:
    def __init__(self, w, h, title):
        self.w, self.h = w, h
        self.out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
                    f'font-family="{FONT}">',
                    f"<title>{escape(title)}</title>",
                    '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
                    f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{NAVY}"/></marker></defs>',
                    f'<rect width="{w}" height="{h}" fill="#ffffff"/>']

    def text(self, x, y, s, size=26, weight="normal", color=NAVY, anchor="middle"):
        self.out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
                        f'text-anchor="{anchor}">{escape(s)}</text>')

    def box(self, x, y, w, h, title, lines=(), done=True, person=False, pending=False, tag=None, size=26):
        fill = TEAL_L if done else "#ffffff"
        dash = "" if done else ' stroke-dasharray="12 8"'
        r = 40 if person else 12
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{TEAL if done else GRAY}" '
                        f'stroke-width="3"{dash}/>')
        n = 1 + len(lines)
        y0 = y + h / 2 - (n - 1) * (size + 8) / 2 + size * 0.35
        self.text(x + w / 2, y0, title, size + 4, "bold", NAVY if done else GRAY)
        for i, s in enumerate(lines, 1):
            self.text(x + w / 2, y0 + i * (size + 8), s, size, color=NAVY if done else GRAY)
        if pending:
            tag = tag or "待驗收"
        if tag:
            tw = 22 * len(tag) + 24
            self.out.append(f'<rect x="{x + w - tw - 8}" y="{y - 18}" width="{tw}" height="36" rx="18" fill="{AMBER}"/>')
            self.text(x + w - tw / 2 - 8, y + 8, tag, 22, "bold", "#ffffff")

    def boundary(self, x, y, w, h, label):
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="none" stroke="{GRAY}" '
                        f'stroke-width="2.5" stroke-dasharray="4 6"/>')
        self.text(x + 20, y + 38, label, 26, "bold", GRAY, "start")

    def arrow(self, pts, label=None, done=True, lx=None, ly=None, anchor="middle", both=False):
        d = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(pts))
        dash = "" if done else ' stroke-dasharray="12 8"'
        start = ' marker-start="url(#ah)"' if both else ""
        self.out.append(f'<path d="{d}" fill="none" stroke="{NAVY if done else GRAY}" stroke-width="3"{dash}'
                        f'{start} marker-end="url(#ah)"/>')
        if label:
            if lx is None:
                (x1, y1), (x2, y2) = pts[0], pts[-1]
                lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 - 14
            for i, s in enumerate(label.split("\n")):
                self.out.append(f'<text x="{lx}" y="{ly + i * 32}" font-size="26" fill="{NAVY if done else GRAY}" '
                                f'text-anchor="{anchor}" paint-order="stroke" stroke="#fff" stroke-width="8">'
                                f'{escape(s)}</text>')

    def legend(self, x, y, with_tag=True):
        self.out.append(f'<rect x="{x}" y="{y}" width="60" height="36" rx="8" fill="{TEAL_L}" stroke="{TEAL}" stroke-width="3"/>')
        self.text(x + 72, y + 28, "已實作（實線）", 26, anchor="start")
        x2 = x + 320
        self.out.append(f'<rect x="{x2}" y="{y}" width="60" height="36" rx="8" fill="#fff" stroke="{GRAY}" stroke-width="3" '
                        'stroke-dasharray="12 8"/>')
        self.text(x2 + 72, y + 28, "規劃中（虛線、白底）", 26, GRAY and "normal", GRAY, "start")
        if with_tag:
            x3 = x2 + 380
            self.out.append(f'<rect x="{x3}" y="{y}" width="112" height="36" rx="18" fill="{AMBER}"/>')
            self.text(x3 + 56, y + 27, "待驗收", 22, "bold", "#fff")
            self.text(x3 + 124, y + 28, "程式完成、待實機驗收", 26, anchor="start")

    def save(self, name):
        self.out.append("</svg>")
        with open(os.path.join(HERE, name), "w", encoding="utf-8") as f:
            f.write("\n".join(self.out) + "\n")
        print("→", os.path.join(HERE, name))


def context():
    s = SVG(1400, 1000, "C4 Level 1 系統情境圖：無鏡頭的浴室守護者")
    s.text(700, 62, "系統情境圖（C4 Level 1）", 44, "bold")
    s.text(700, 108, "誰會用、跟哪些外部系統連接", 28, color=GRAY)
    s.box(80, 170, 360, 170, "長者", ["在浴室活動", "不用穿戴、不用按"], person=True)
    s.box(940, 170, 360, 170, "家屬", ["收警報、看作息", "確認是不是誤報"], person=True)
    s.box(40, 470, 340, 140, "展示操作者", ["開機檢查、重播"], person=True)
    s.box(480, 430, 440, 200, "無鏡頭浴室守護系統", ["兩片 ESP32 ＋ 一台筆電", "WiFi CSI 偵測跌倒與作息"])
    s.box(60, 770, 380, 150, "Claude API", ["作息報告文字改寫"], pending=True)
    s.box(510, 770, 380, 150, "LINE", ["Messaging API"], done=False)
    s.box(960, 770, 380, 150, "Telegram", ["跌倒與系統推播"], pending=True, tag="待實拍")
    s.arrow([(330, 340), (560, 430)], "WiFi 訊號被人體反射\n（沒有鏡頭、沒有影像）", lx=300, ly=385)
    s.arrow([(850, 430), (1060, 340)], "儀表板：看作息、\n標記誤報", lx=1000, ly=405, anchor="start", both=True)
    s.arrow([(380, 540), (480, 540)], None)
    s.arrow([(560, 630), (300, 770)], "只送統計數字", lx=330, ly=700, both=True)
    s.arrow([(700, 630), (700, 770)], "推播（規劃中）", done=False, lx=715, ly=712, anchor="start")
    s.arrow([(840, 630), (1100, 770)], "警報文字", lx=1010, ly=690, anchor="start")
    s.arrow([(1340, 845), (1375, 845), (1375, 255), (1300, 255)], None)
    s.legend(110, 950)
    s.save("c4_context.svg")


def container():
    s = SVG(1400, 1300, "C4 Level 2 容器圖：無鏡頭的浴室守護者")
    s.text(700, 62, "容器圖（C4 Level 2）", 44, "bold")
    s.text(700, 108, "系統裡有哪些程式、資料怎麼流", 28, color=GRAY)
    s.boundary(40, 140, 1320, 230, "浴室")
    s.box(90, 195, 540, 150, "ESP32-S3 A：發射", ["官方 csi_send", "ESP-NOW 廣播，約 91 封包/秒"])
    s.box(770, 195, 540, 150, "ESP32-S3 B：接收", ["自製 csi_recv_custom", "鎖定增益、只輸出 HT-LTF"])
    s.arrow([(630, 270), (770, 270)], "WiFi", lx=700, ly=255)
    s.boundary(40, 410, 1320, 620, "邊緣電腦（筆電，本機運算、不上傳 CSI）")
    s.box(90, 470, 560, 190, "即時偵測 realtime.py", ["前處理・兩段式跌倒 RF", "展場模式：現場校正＋規則"])
    s.box(760, 470, 550, 190, "觀察品質閘門", ["正常／品質下降／無法判定", "掉包、中斷、太吵就不判斷"], pending=True)
    s.box(90, 730, 560, 140, "事件資料庫 SQLite", ["Event Schema v1（events.db）"])
    s.box(760, 730, 550, 140, "每日統計＋作息報告", ["規則算數字、AI 只改寫"], pending=True)
    s.box(420, 910, 560, 100, "家屬儀表板（127.0.0.1）", [], pending=True)
    s.arrow([(1040, 345), (1040, 392), (590, 392), (590, 470)], None)
    s.text(1060, 400 + 36, "USB 序列埠 1.5 Mbaud、約 89 筆/秒", 26, anchor="end")
    s.arrow([(760, 565), (650, 565)], None, both=True)
    s.arrow([(370, 660), (370, 730)], "事件", lx=385, ly=705, anchor="start")
    s.arrow([(650, 800), (760, 800)], None)
    s.arrow([(1035, 870), (1035, 960), (980, 960)], None)
    s.arrow([(370, 870), (370, 960), (420, 960)], None)
    s.box(90, 1110, 380, 130, "Telegram", ["跌倒・系統推播"], pending=True, tag="待實拍")
    s.box(510, 1110, 380, 130, "LINE", ["Messaging API"], done=False)
    s.box(930, 1110, 380, 130, "Claude API", ["只收統計數字"], pending=True)
    s.arrow([(90, 600), (62, 600), (62, 1075), (280, 1075), (280, 1110)], None)
    s.text(300, 1068, "警報文字", 26, anchor="start")
    s.arrow([(280, 1075), (700, 1075), (700, 1110)], None, done=False)
    s.arrow([(1200, 870), (1200, 1110)], "統計數字", lx=1215, ly=1070, anchor="start", both=True)
    s.legend(110, 1262)
    s.save("c4_container.svg")


if __name__ == "__main__":
    context()
    container()
