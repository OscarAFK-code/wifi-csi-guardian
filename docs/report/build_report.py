"""
build_report.py — 把報告內容填進官方的作品說明書範本（official_template.docx）
用法（系統 Python，裡面有 python-docx）：
  /usr/bin/python3 -E docs/report/build_report.py
輸出：docs/report/作品說明書.docx（隊名、指導老師、隊員請自己在 Word 裡填；目錄打開時按「是」更新頁碼）
數字全部來自 docs/progress.md 與 results/（2026/12/01 期末考）
"""
import copy
import os

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TEMPLATE = os.path.join(HERE, "official_template.docx")
OUT = os.path.join(HERE, "作品說明書.docx")

TITLE = "無鏡頭的浴室守護者：以 WiFi CSI 與兩段式機器學習偵測長者跌倒"
SCHOOL = "國立臺灣海洋大學"
DIVISION = "資電領域"

ABSTRACT = (
    "浴室是長者最容易跌倒、卻最不適合裝鏡頭的地方。本作品以兩片 ESP32-S3 收發 WiFi 訊號、讀取通道狀態資訊（CSI），"
    "不裝鏡頭、不需穿戴即可偵測浴室跌倒。我們自製接收端韌體，使接收率由每秒 69 筆提升到 89 筆、遺失率由 24% 降到約 2%，"
    "並在實際浴室以 4 位受試者、4 段錄製收集 48 次模擬跌倒與易混淆動作。分析發現跌倒與快速坐下在倒下瞬間難以區分，"
    "關鍵在倒下後是否靜止，因此設計「動作尖峰候選＋隨機森林確認」的兩段式模型，並完成即時警報系統。"
    "在模型凍結後才收集的期末測試中，跌倒召回率 58%、每小時誤報 5.7 次、F1 0.67，優於規則法與 1D-CNN。"
)

EA_FONT, LATIN_FONT = "標楷體", "Times New Roman"


# ---------------------------------------------------------------- 格式小工具
def set_font(run, size=12, bold=None, color=None):
    run.font.name = LATIN_FONT
    run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for k in ("w:ascii", "w:hAnsi", "w:cs"):
        rf.set(qn(k), LATIN_FONT)
    rf.set(qn("w:eastAsia"), EA_FONT)


def add_runs(p, text, size=12, bold=None):
    """**粗體** 用兩個星號標記"""
    parts = text.split("**")
    for i, t in enumerate(parts):
        if t:
            set_font(p.add_run(t), size, bold=True if i % 2 else bold)


def fmt(p, indent=True, align=None, before=0, after=4, line=1.5, left=0.0, hanging=0.0):
    pf = p.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(before), Pt(after), line
    if indent:
        pf.first_line_indent = Pt(24)
    if left:
        pf.left_indent = Cm(left)
    if hanging:
        pf.first_line_indent = Cm(-hanging)
    if align is not None:
        pf.alignment = align


def cell_borders(table):
    tbl = table._tbl
    tblPr = tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"), e.set(qn("w:sz"), "6"), e.set(qn("w:space"), "0"), e.set(qn("w:color"), "808080")
        b.append(e)
    tblPr.append(b)


def shade(cell, color="E8EEF0"):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"), sh.set(qn("w:color"), "auto"), sh.set(qn("w:fill"), color)
    tcPr.append(sh)


# ---------------------------------------------------------------- 內容（區塊）
# ("h2", 文字) ("h3", 文字) ("p", 文字) ("list", [文字...]) ("fig", 檔案, 寬 cm, 圖說)
# ("table", 表名, [表頭], [[列]...], [欄寬 cm])
FIG = lambda *p: os.path.join(ROOT, *p)
n_fig = [0]
n_tab = [0]

SECTIONS = {}

SECTIONS["一、"] = [
    ("h2", "（一）創作動機"),
    ("p", "世界衛生組織指出，跌倒是全球非故意傷害死亡的第二大原因，而 60 歲以上的長者是致命跌倒人數最多的族群 [1]。台灣已於 2025 年邁入超高齡社會 [2]，"
          "獨居或白天獨處的長者愈來愈多。浴室地板潮濕濕滑、空間狹小又有硬質磁磚與馬桶，是家中最危險的地方之一；"
          "而且長者在浴室跌倒後若無法自行起身或呼救，可能要過很久才被家人發現，延誤送醫。"),
    ("p", "現有的跌倒偵測方式在浴室都有明顯的缺點：**鏡頭**會侵犯隱私，沒有人願意在浴室裝攝影機；**穿戴式裝置**（手環、手錶）洗澡時常被拿下，"
          "長者也容易忘記配戴；**緊急按鈕**需要跌倒的人還有意識、而且摸得到按鈕；**壓力地墊或雷達**則需要額外的專用設備與安裝成本。"),
    ("p", "我們注意到家家戶戶都有的 WiFi 訊號其實會被人體影響：人在房間裡移動、跌倒、躺下時，WiFi 訊號在空間中反射的路徑會跟著改變。"
          "如果能從 WiFi 訊號的細微變化判斷「有人跌倒了」，就能做到**不裝鏡頭、不需穿戴、不需要長者做任何事**的浴室守護。"),
    ("h2", "（二）目的"),
    ("list", [
        "1. 用兩片低成本的 ESP32-S3 微控制器擷取 WiFi 通道狀態資訊（CSI），在真實浴室（包含淋浴區、隔著乾濕分離門）偵測跌倒。",
        "2. 不使用現成的 AI 服務：自己設計錄製流程、自己收集與標註資料、自己訓練模型，並比較規則法、隨機森林（Random Forest）與 1D-CNN。",
        "3. 用嚴格的方法評估真實能力：依錄製時段切分資料、模型架構先凍結再測試，避免「看著考卷改答案」造成的過度樂觀。",
        "4. 長期目標：除了即時跌倒警報外，記錄長者在浴室的活動狀態，再由大型語言模型整理成給家人的作息報告。",
    ]),
]

SECTIONS["二、"] = [
    ("h2", "（一）WiFi 通道狀態資訊（CSI）"),
    ("p", "WiFi 訊號從發射端到接收端時，會經由牆壁、地板、家具與人體的多次反射，同時從好幾條路徑抵達，就像在浴室裡說話會聽到回音一樣。"
          "現代 WiFi（802.11n）把一個頻道切成上百個「子載波」（不同頻率的小頻道）同時傳送，接收端為了正確解碼，會估計每一個子載波的振幅與相位改變，"
          "這組數字就是通道狀態資訊（Channel State Information, CSI）[3]。人站在不同位置、做不同動作時，反射路徑改變，各子載波的振幅也隨之改變，"
          "因此 CSI 可以當作「看不到影像的感測器」。"),
    ("h2", "（二）相關研究與產品"),
    ("p", "WiFi 感測已有不少研究：WiFall [4] 與 RT-Fall [5] 證明了用一般 WiFi 設備的 CSI 偵測跌倒的可行性；Ma 等人的綜述 [6] 整理了以 CSI 進行人員偵測、動作辨識與生命徵象量測的方法。"
          "早期研究多使用特定的筆電網卡（如 Intel 5300 搭配 CSI Tool [3]），近年樂鑫（Espressif）開放 ESP32 系列晶片的 CSI 擷取功能 [7]，"
          "讓每片只要數百元的微控制器也能取得 CSI，使 WiFi 感測有機會真正普及到一般家庭。"),
    ("p", "市面上的跌倒偵測產品主要是穿戴式（智慧手錶的跌倒偵測）、影像式（居家攝影機的 AI 跌倒辨識）與毫米波雷達感測器。"
          "與這些產品相比，本作品不需要長者配戴任何裝置、不拍攝任何影像，硬體只需要兩片 ESP32-S3 開發板與一台電腦，成本低且容易安裝。"),
    ("h2", "（三）本作品的定位"),
    ("p", "多數 WiFi 跌倒研究在客廳、實驗室等開放空間進行。浴室空間小、有乾濕分離門、受試者還要在淋浴區活動，訊號條件更複雜；"
          "此外，用低成本 ESP32 收到的原始 CSI 有封包遺失、增益跳動等問題。本作品從韌體、資料收集、前處理到模型與評估全部自行完成，"
          "並特別重視「換一天、換一批資料後是否仍然有效」。"),
]

SECTIONS["三、"] = [
    ("h2", "（一）系統架構"),
    ("p", "系統分為三層（圖 1）：① 感測層：發射端 A 以 ESP-NOW 廣播每秒約 91 個封包，接收端 B 擷取每個封包的 CSI，經 USB 傳到浴室外的電腦；"
          "② 前處理層：把原始 CSI 轉成 114 個有效子載波 × 每秒 100 點的振幅序列，並計算「動作指數」；"
          "③ AI 模型層：兩段式跌倒偵測（動作尖峰候選 → 隨機森林確認）負責即時警報，另一個隨機森林負責辨識 5 種活動狀態，供作息紀錄使用。"
          "前處理程式在訓練與即時推論時共用同一份，確保兩邊的計算完全一致。"),
    ("fig", FIG("docs", "report", "fig_architecture.png"), 16.5, "系統架構（虛線為開發中的功能）"),
    ("h2", "（二）硬體與浴室擺位"),
    ("p", "硬體為兩片 ESP32-S3 開發板（S3-N16R8 模組，使用板上的 PCB 天線）。浴室為長方形，左側是淋浴區，中間有壓克力乾濕分離門，右側依序為洗手台、馬桶，門在右下角（圖 2）。"
          "發射端 A 放在淋浴區離門最遠的角落，接收端 B 放在門邊的牆上，兩片都離地 60 cm、直立、天線朝上、正面相對，使 A–B 連線斜穿淋浴區與乾區的空地。"
          "B 用 USB 延長線連到浴室外的電腦，電腦與等待的人都固定在門外。收資料期間板子、乾濕分離門與軟墊都貼膠帶標記並拍照，位置不再變動。"),
    ("p", "擺位是經過實測決定的。第一次擺位（A 在淋浴區左下角、B 放在馬桶上）時，人在淋浴區走動的動作指數只有沒人時的 1.5 倍，"
          "坐到地上、躺下的最高值也只有 5.7，幾乎看不到跌倒；調整成現在的對角擺位後，乾區與淋浴區走動分別提升到 3.1 倍與 3.3 倍，"
          "坐地、躺下會先出現尖峰（最高 32）、躺著不動時再降回沒人的水準，才開始正式收資料。"),
    ("fig", FIG("docs", "report", "fig_bath_layout_nb.png"), 13.5, "浴室擺位示意圖（非比例）"),
    ("h2", "（三）自製接收端韌體"),
    ("p", "使用官方範例韌體時，我們發現接收端每秒只輸出 69 筆、遺失 24%。用發射端的封包流水號逐一比對後，確認瓶頸不在發射端（實際每秒發送 91 筆），"
          "而是序列埠被塞滿：官方範例每筆輸出約 1,340 位元組（含無用的 LLTF 欄位與另外一行增益資訊），921,600 baud 的上限只能傳 69 筆。"
          "此外，官方韌體的自動增益會隨環境跳動，同樣的動作在不同時間量到的振幅不一樣。我們因此自行修改接收端韌體 csi_recv_custom（表 1）。"),
    ("table", "接收端韌體修改前後（實測）",
     ["項目", "官方範例 csi_recv", "自製 csi_recv_custom"],
     [["序列埠速度", "921,600 baud", "1,500,000 baud"],
      ["輸出內容", "LLTF＋HT-LTF 共 384 個數字，乘上補償增益", "只輸出 HT-LTF（128 個子載波）原始 int8"],
      ["增益", "自動調整，AGC 30～45、FFT −25～+20 跳動", "開機時用前 100 筆鎖定，之後固定"],
      ["接收端每秒輸出", "69 筆", "88.6 筆"],
      ["封包遺失率", "24%", "2.6%"],
      ["序列埠使用率", "約 100%（塞滿）", "53%"]],
     [3.4, 6.3, 6.3]),
    ("p", "試過 2,000,000 baud 時，ESP-IDF 的輸出有 34～42% 是亂碼，因此改用穩定的 1,500,000 baud。增益鎖定需要開機那 1 秒浴室裡沒有人，"
          "我們寫了遠端重開工具，從浴室外的電腦透過 USB 序列晶片的 RTS 腳重開接收端，不必進浴室碰板子。"),
    ("h2", "（四）資料收集：語音帶動作，時間表就是標籤"),
    ("p", "浴室不能裝鏡頭，所以無法用影片標註。我們寫了錄製程式 record_session：電腦用語音依腳本帶受試者做動作，語音的時間表直接存成標籤；"
          "CSI 由背景執行緒整場連續錄製，每個區塊結束後即時顯示封包率與遺失率，有問題可以當場作廢重錄。每段錄製的開頭與結尾都錄「沒人」的浴室，"
          "用來校正與檢查環境有沒有改變。動作腳本包含："),
    ("list", [
        "1. 日常動作：乾區與淋浴區走動、在洗手台洗手、坐馬桶滑手機、站著不動。",
        "2. 困難負樣本（容易被誤認成跌倒的動作）：快速坐下、彎腰撿東西、蹲下、坐到地上，各 3 次。",
        "3. 模擬跌倒：往前、往側邊、往後倒，乾區與淋浴區各一組，倒下後躺著不動，再起身。",
    ]),
    ("p", "安全方面，跌倒一律在乾燥地板上鋪軟墊、慢慢倒（往後倒時先蹲低、手先撐地），受試者事先簽署同意書，全程不保存任何影像。"
          "我們共錄製 4 段資料（表 2），4 位受試者以代號 P1～P4 表示；同一個人在不同錄製中使用同一個代號，以便評估時確實排除「見過的人」。"),
    ("table", "正式資料（皆在同一間浴室、同一個擺位）",
     ["代號", "時間", "受試者", "長度", "跌倒", "接收率／遺失率", "用途"],
     [["S01", "12/01 00:45", "P1、P2、P3", "40.8 分", "18 次", "89.1 筆/秒／2.0%", "訓練（開發集）"],
      ["S02", "12/01 17:53", "P1、P4、P3", "41.6 分", "18 次", "83.9 筆/秒／7.7%", "訓練（跨天）"],
      ["S03", "12/01 19:17", "P1、P3", "28.3 分", "9 次", "89.3 筆/秒／1.7%", "期末測試"],
      ["S03b", "12/01 19:56", "P1", "4.7 分", "3 次", "88.9 筆/秒／2.2%", "期末測試（補錄）"],
      ["合計", "", "4 人", "115.4 分", "48 次", "", ""]],
     [1.3, 2.4, 2.4, 1.7, 1.4, 3.6, 3.2]),
    ("p", "S03 錄製時有一個區塊（P1 淋浴區跌倒）當場作廢，因此在同一個增益設定下立刻補錄成 S03b；兩者「沒人」時的訊號形狀相關係數 0.993，視為同一場期末測試。"),
    ("h2", "（五）前處理"),
    ("list", [
        "1. 子載波：只取 HT-LTF 的 114 個有效子載波（去掉保護頻帶與中間空白），固定不變，訓練與即時系統完全相同。",
        "2. 每封包正規化：我們發現接收端有 0～25% 的封包整包振幅剛好變成 2 倍或一半（推測是晶片內部縮放檔位切換），標頭欄位看不出來。"
        "把每個封包除以自己的平均振幅後，沒人時的雜訊降低了約 93%。",
        "3. 時間對齊：用接收端自己的時間戳把不規則的封包內插成每秒 100 點，補掉少量遺失的封包。",
        "4. 因果平滑與動作指數：只用「過去」的資料做 0.1 秒平滑（即時系統才能用一樣的算法），再計算 0.5 秒內子載波的變化量，稱為動作指數。",
        "5. 校正：每段錄製開頭沒人時，取最安靜的 20 秒當作「空浴室」的基準形狀與動作指數基準，後面都用相對於基準的倍數表示。",
    ]),
    ("h2", "（六）關鍵發現：跌倒要看「倒下之後」"),
    ("p", "一開始我們預期跌倒會有特別大的動作尖峰，但實測發現並非如此（圖 3 右）：跌倒尖峰的中位數是沒人時的 13.6 倍，快速坐下反而有 18.4 倍；"
          "單看尖峰高度區分跌倒和困難負樣本，AUC 只有 0.54，等於用猜的。真正的差別在尖峰之後：跌倒後 2.5～7.5 秒，人躺在地上不動，"
          "動作指數降回沒人時的 1.00 倍；快速坐下之後人還會繼續活動，平均仍有 3.55 倍。圖 3 左則顯示跌倒前後子載波的形狀也明顯改變（躺姿和站姿的反射不同）。"),
    ("fig", FIG("docs", "report", "fig_fall_vs_sitfast.png"), 16.5, "左：一次跌倒的 CSI 與動作指數；右：跌倒與快速坐下的動作指數（對齊尖峰）"),
    ("h2", "（七）兩段式跌倒偵測模型"),
    ("p", "根據上述發現，我們把跌倒偵測拆成兩段："),
    ("list", [
        "1. 候選：動作指數出現局部最高點、且超過校正基準的 3.5 倍，就產生一個候選（S01 的 18 次跌倒全部都有候選）。",
        "2. 確認：以隨機森林（Random Forest [8]）判斷候選是不是跌倒。特徵共 33 個，涵蓋尖峰前 4 秒（原本在做什麼）、尖峰附近、"
        "尖峰後 2.5～7.5 秒（有沒有躺著不動）的動作指數統計，以及子載波形狀與空浴室的差異。",
        "3. 門檻：判斷為跌倒的機率門檻只用訓練資料決定（訓練資料中的受試者輪流留一人選出 F1 最高的門檻），測試資料不參與任何選擇。",
    ]),
    ("p", "另一個隨機森林負責活動狀態：每 0.5 秒取一個 2 秒視窗，用 36 個特徵（動作大小、時間變化、頻譜、與空浴室的形狀差異）分成沒人、活動、靜止、跌倒、躺地 5 類，"
          "供作息紀錄使用。作為對照，我們也實作了規則法（規則 A：尖峰超過門檻就警報；規則 B：尖峰之後還要持續不動才警報）與 1D-CNN"
          "（直接輸入 114 個子載波＋動作指數，同樣做兩個任務，約 2 萬與 7.8 萬個參數，在 Apple Silicon 的 GPU 上訓練）。"),
    ("h2", "（八）嚴謹的評估設計"),
    ("p", "相鄰的 2 秒視窗幾乎一模一樣，若把資料隨機打散再切訓練／測試，準確率會虛高。因此我們一律依「錄製」與「受試者」切分，並以事件為單位評估："
          "每一次跌倒有沒有在時間內發出警報（召回率），以及沒有跌倒的時候每小時誤報幾次；15 秒內的多次警報只算一次。評估分成四個層次："),
    ("list", [
        "1. 開發：S01 內「留一人」（2 人訓練、測沒看過的第 3 人），只用這一層決定模型架構，並在 12/01 凍結架構。",
        "2. 跨天：S01 與 S02 互相訓練、測試，檢查換一天是否仍然有效。",
        "3. 合併：S01＋S02 一起訓練，留一人測試沒看過的人。",
        "4. 期末考：在任何模型看過 S03 之前，宣告「最終模型＝S01＋S02 合併訓練」並凍結，再收 S03 與 S03b 測試，結果直接寫進報告、不再修改。",
    ]),
    ("h2", "（九）與同質性作品比較及特色"),
    ("table", "與其他跌倒偵測方式的比較",
     ["方式", "隱私", "需要長者配合", "浴室適用性", "硬體成本"],
     [["攝影機＋影像辨識", "低（拍攝影像）", "不需要", "不適合", "中"],
      ["穿戴式（手環、手錶）", "高", "需要配戴、充電", "洗澡時常拿下", "中"],
      ["緊急按鈕", "高", "跌倒後要能按", "要摸得到", "低"],
      ["毫米波雷達", "高", "不需要", "可", "中～高"],
      ["本作品（WiFi CSI）", "高（無影像）", "不需要", "實測可（含淋浴區）", "低（兩片 ESP32-S3）"]],
     [4.2, 2.8, 3.2, 3.4, 3.4]),
    ("list", [
        "1. 無鏡頭、無穿戴：只用 WiFi 訊號，不拍任何影像，長者不需要做任何事。",
        "2. 從韌體做起：找出官方範例的序列埠瓶頸與增益跳動問題，自製韌體讓接收率提升 28%、遺失率由 24% 降到 2.6%。",
        "3. 真實浴室：在有淋浴區、乾濕分離門的浴室實測，並收集快速坐下、彎腰、蹲下等困難負樣本。",
        "4. 以資料發現設計方法：用實測證明「看倒下之後」才是關鍵，設計出兩段式模型。",
        "5. 誠實的評估：依錄製時段與受試者切分、先凍結再測試，報告「換一天」與「沒看過的人」的真實成績。",
    ]),
    ("h2", "（十）即時偵測系統"),
    ("p", "即時程式直接呼叫訓練時的同一組前處理、候選特徵與最終版隨機森林，確保線上與離線的計算一致。啟動時浴室要沒人，"
          "程式先收 60 秒資料、挑最安靜的 20 秒當作空浴室的基準；之後每收到封包就更新動作指數，出現尖峰後再等 7.5 秒，"
          "確認倒下後是否靜止，交給隨機森林判斷。機率超過訓練時選定的門檻（0.40）就發出警報：畫面變紅、電腦語音提示，"
          "並可透過 Telegram 推播給家人；同一事件 15 秒內只通知一次。警報約在倒下後 8 秒發出。程式同時把原始 CSI 存檔，之後可以重播分析。"),
    ("p", "為了確認即時系統和本報告的離線評估是同一個系統，我們把期末考的原始錄製檔每 0.1 秒一批餵進即時程式重播（表 4）。"
          "兩者的動作指數比值中位數 1.002、相關係數 0.999；同一個候選的跌倒機率差異中位數只有 0.000～0.003。"
          "事件層級上，即時版抓到 6/12 次跌倒、每小時誤報 2.8 次（離線 7/12、5.7 次），差異來自門檻附近的少數候選："
          "即時版只用啟動後 60 秒校正，基準值和離線版略有不同。"),
    ("table", "重播驗證：把期末考的原始資料餵進即時系統",
     ["項目", "離線評估", "即時系統重播"],
     [["校正基準（S03）", "1.491", "1.505（形狀相關 1.000）"],
      ["同一候選的跌倒機率差異", "—", "中位數 0.000～0.003、最大 0.095"],
      ["抓到跌倒", "7/12", "6/12"],
      ["誤報（次/小時）", "5.7", "2.8"],
      ["F1", "0.67", "0.63"]],
     [5.2, 4.4, 6.4]),
    ("fig", FIG("docs", "report", "fig_realtime_sim.png"), 14.0,
     "即時系統畫面（以 S03b 錄製資料模擬播放）：倒下後約 8 秒畫面變紅並語音警報；下方為 CSI 熱圖與動作指數，紅點為判定為跌倒的候選"),
    ("h2", "（十一）開發工具與生成式 AI 使用聲明"),
    ("p", "本作品的所有模型（規則法、隨機森林、1D-CNN）均由團隊自行收集資料、自行標註與訓練，使用 scikit-learn [9] 與 PyTorch [10]，"
          "未使用任何預訓練模型或雲端 AI 推論服務，也未使用中國或中資的模型、API 或 MCP 工具。感測硬體為樂鑫（Espressif）的 ESP32-S3 微控制器，"
          "僅用於收發 WiFi 與擷取 CSI；發射端使用官方 esp-csi 範例程式 [7]，接收端韌體為團隊自行修改。"
          "開發過程中，我們使用 Anthropic 的 Claude（Claude Code）作為程式撰寫、資料分析與文件整理的輔助工具；所有實驗設計、資料收集與實驗數據皆由團隊實際完成與量測。"),
]

SECTIONS["四、"] = [
    ("h2", "（一）開發階段：S01 留一人"),
    ("p", "表 5 是 S01 內留一人的結果（每次用 2 個人訓練、測第 3 個人，輪 3 次，共 18 次跌倒）。不論隨機森林或 CNN，「兩段式」都遠比只看 2 秒視窗好："
          "隨機森林從 3/18 提升到 13/18，證實跌倒偵測的關鍵在倒下之後。特徵消融也顯示，最重要的特徵全部是尖峰之後的統計；只用動作指數的隨機森林就已勝過手調的規則 B（11/18 對 7/18）。"),
    ("table", "S01 留一人（開發集，18 次跌倒）",
     ["方法", "抓到跌倒", "清楚的跌倒", "誤報（次/小時）", "F1"],
     [["規則 A：只看尖峰", "12/18", "10/12", "148.7", "0.09"],
      ["規則 B：尖峰後不動", "7/18", "7/12", "18.9", "0.41"],
      ["隨機森林：2 秒視窗", "3/18", "3/12", "2.4", "0.27"],
      ["隨機森林：兩段式", "13/18", "11/12", "9.4", "0.74"],
      ["1D-CNN：2 秒視窗", "2/18", "1/12", "9.4", "0.17"],
      ["1D-CNN：兩段式", "13/18", "10/12", "51.9", "0.39"]],
     [5.0, 2.6, 2.8, 3.2, 2.0]),
    ("h2", "（二）跨天測試與合併訓練"),
    ("p", "只用一天的資料訓練、拿另一天測試時，三種方法都明顯退步（表 6）。診斷後發現模型仍然有能力把跌倒排在前面（候選層級 AUC 0.87～0.93），"
          "問題在「尺度」：S02 錄製時接收端鎖到較低的類比增益，沒人時的雜訊大了約 50%，整體動作指數比 S01 大 1.4～1.5 倍，用一天學到的門檻搬到另一天就不準。"
          "把兩天合併訓練後，留一人的隨機森林 F1 由 0.49（同一天）、0.48（另一天）提升到 0.53，活動辨識由 0.32（另一天）回到 0.50。"),
    ("table", "跨天測試（各 18 次跌倒）",
     ["方法", "S01 訓練 → S02 測試", "S02 訓練 → S01 測試"],
     [["規則 B", "6/18、10.9 次/時、F1 0.41", "13/18、48.0 次/時、F1 0.41"],
      ["隨機森林：兩段式", "4/18、6.5 次/時、F1 0.32", "13/18、41.4 次/時、F1 0.49"],
      ["1D-CNN：兩段式", "0/18、0 次/時、F1 0.00", "6/18、50.1 次/時、F1 0.21"]],
     [4.2, 5.9, 5.9]),
    ("h2", "（三）期末考：凍結後的最終測試"),
    ("p", "最終模型以 S01＋S02 合併訓練，在完全沒看過的 S03＋S03b 上測試（12 次跌倒、21 分鐘的日常與困難動作）。結果如表 7 與圖 5："
          "**兩段式隨機森林抓到 7/12 次跌倒（清楚的跌倒 5/7），每小時誤報 5.7 次，F1 0.67，是三種方法中最好的**。"
          "1D-CNN 雖然抓到 10/12，但誤報多了 16 倍；規則 B 因為 S03 沒人時的雜訊比訓練資料大 1.4 倍、跌倒又偏輕，只抓到 2/12。"),
    ("table", "期末考：S01＋S02 訓練 → S03＋S03b 測試（12 次跌倒）",
     ["方法", "抓到跌倒", "清楚的跌倒", "誤報（次/小時）", "F1"],
     [["規則 A：只看尖峰", "11/12", "7/7", "167.6", "0.14"],
      ["規則 B：尖峰後不動", "2/12", "2/7", "5.7", "0.25"],
      ["隨機森林：兩段式（最終版）", "7/12", "5/7", "5.7", "0.67"],
      ["1D-CNN：兩段式", "10/12", "6/7", "90.9", "0.11"]],
     [5.4, 2.6, 2.8, 3.2, 1.6]),
    ("fig", FIG("results", "compare_S01+S02_to_S03+S03b.png"), 16.5,
     "期末考。左：跌倒警報（點＝用訓練資料選的門檻，線＝改變門檻的結果，越靠左上越好）；右：活動狀態各類 F1"),
    ("p", "隨機森林在誤報 0 次時仍能抓到 5/12；漏掉的 5 次中有 3 次是「慢慢倒」的弱跌倒。學習曲線（表 8）顯示兩天合併訓練最好，"
          "但與只用 S01 只差 0.04，在 12 次跌倒的規模下屬於誤差範圍；合併的主要好處是穩定，只用 S02 訓練時會選出過低的門檻，誤報大增。"),
    ("table", "學習曲線：同一份期末考，只改變訓練資料",
     ["訓練資料", "隨機森林：兩段式", "活動辨識 macro F1"],
     [["只用 S01", "6/12、2.8 次/時、F1 0.63", "0.31"],
      ["只用 S02", "8/12、42.6 次/時、F1 0.43", "0.29"],
      ["S01＋S02（最終版）", "7/12、5.7 次/時、F1 0.67", "0.32"]],
     [4.6, 7.0, 4.4]),
    ("h2", "（四）活動狀態辨識"),
    ("p", "5 類活動辨識在 S01 留一人時 macro F1 為 0.49（沒人 0.64、活動 0.81、靜止 0.56、躺地 0.38），期末考降到 0.32。主要原因是「沒人」被誤認成「靜止」或「活動」："
          "S03 沒人時的雜訊比訓練資料大，模型把雜訊較大的空浴室當成有人。活動（走動）在各種測試中都穩定在 0.73 以上。"),
    ("h2", "（五）成績總整理"),
    ("table", "兩段式隨機森林在不同評估方式下的跌倒 F1",
     ["評估方式", "意義", "F1"],
     [["S01 留一人", "同一晚、沒看過的人（偏樂觀）", "0.74"],
      ["跨天（S01→S02／S02→S01）", "只用一天訓練、測另一天", "0.32／0.49"],
      ["S01＋S02 合併留一人", "兩天訓練、沒看過的人", "0.53"],
      ["期末考（S01＋S02 → S03＋S03b）", "凍結後才收集的資料、換一天", "0.67"]],
     [6.0, 7.4, 2.6]),
    ("p", "同一晚的留一人成績（0.74）會高估真實表現，換一天後會下降；把不同天的資料合併訓練可以明顯改善穩定性。"
          "期末考的 2 位受試者在訓練資料中出現過，因此 0.67 代表「換一天」的能力；「沒看過的人」則以合併留一人的 0.53 為準。"),
]

SECTIONS["五、"] = [
    ("h2", "（一）結論"),
    ("list", [
        "1. 用兩片低成本 ESP32-S3 與自製韌體，可以在真實浴室（包含淋浴區、隔著乾濕分離門）不裝鏡頭地偵測跌倒：期末考抓到 7/12 次跌倒、清楚的跌倒 5/7，每小時誤報 5.7 次。",
        "2. 跌倒偵測的關鍵是「倒下之後是否靜止」，而不是倒下瞬間的動作大小。兩段式設計讓隨機森林的跌倒 F1 從 0.27 提升到 0.74（S01 留一人）。",
        "3. 資料量少時，結合領域知識的特徵＋隨機森林比 1D-CNN 可靠：在期末考中兩者召回率相近，但 CNN 的誤報是隨機森林的 16 倍。",
        "4. 嚴格評估很重要：只在同一晚的資料上測試會高估；依錄製時段切分、先凍結再測試，才能看到換一天之後的真實成績。",
        "5. 即時系統與離線評估共用同一套程式，重播驗證結果一致（6/12 對 7/12），可以直接在現場展示。",
    ]),
    ("h2", "（二）限制"),
    ("list", [
        "1. 受試者 4 人、跌倒 48 次，皆為年輕人在軟墊上的模擬跌倒，為了安全動作偏慢，與長者真實跌倒仍有差距；慢慢倒的弱跌倒只抓到 2/5。",
        "2. 環境變化會改變訊號尺度：接收端鎖定的增益、板子位置、門外的人都會影響雜訊大小，使活動辨識換一天後由 0.49 降到 0.32。",
        "3. 誤報率是在困難動作非常密集的錄製流程中量得，不等於一般使用時的誤報率；模型也與這間浴室的擺位綁定，換地點需要重新校正與收資料。",
    ]),
    ("h2", "（三）未來工作與建議"),
    ("list", [
        "1. 長期實測：即時系統已完成，下一步是長時間的日常使用測試，量測一般生活下的誤報率，並加入家人常用的 LINE Messaging API 通知。",
        "2. 尺度校正：每次開機自動估計空浴室的雜訊大小並正規化，降低換一天、換環境時的退步；並增加受試者與錄製天數，收集長時間的日常使用資料。",
        "3. 作息報告：把活動狀態整理成每日紀錄，由大型語言模型（如 Claude、Gemini）寫成給家人的文字報告，並製作儀表板。",
        "4. 延伸研究：躺地時 CSI 出現約每分鐘 18 次的週期變化，可能是呼吸，未來可用於判斷跌倒後的生命徵象。",
    ]),
]

SECTIONS["六、"] = [
    ("ref", [
        "[1] World Health Organization, \"Falls,\" Fact sheet, Apr. 2021. https://www.who.int/news-room/fact-sheets/detail/falls",
        "[2] 國家發展委員會，「中華民國人口推估（2024 年至 2070 年）」，2024。",
        "[3] D. Halperin, W. Hu, A. Sheth, and D. Wetherall, \"Tool release: Gathering 802.11n traces with channel state information,\" "
        "ACM SIGCOMM Computer Communication Review, vol. 41, no. 1, p. 53, 2011.",
        "[4] Y. Wang, K. Wu, and L. M. Ni, \"WiFall: Device-free fall detection by wireless networks,\" "
        "IEEE Transactions on Mobile Computing, vol. 16, no. 2, pp. 581–594, 2017.",
        "[5] H. Wang, D. Zhang, Y. Wang, J. Ma, Y. Wang, and S. Li, \"RT-Fall: A real-time and contactless fall detection system with commodity WiFi devices,\" "
        "IEEE Transactions on Mobile Computing, vol. 16, no. 2, pp. 511–526, 2017.",
        "[6] Y. Ma, G. Zhou, and S. Wang, \"WiFi sensing with channel state information: A survey,\" ACM Computing Surveys, vol. 52, no. 3, Art. 46, 2019.",
        "[7] Espressif Systems, \"ESP-CSI,\" GitHub repository. https://github.com/espressif/esp-csi",
        "[8] L. Breiman, \"Random forests,\" Machine Learning, vol. 45, no. 1, pp. 5–32, 2001.",
        "[9] F. Pedregosa et al., \"Scikit-learn: Machine learning in Python,\" Journal of Machine Learning Research, vol. 12, pp. 2825–2830, 2011.",
        "[10] A. Paszke et al., \"PyTorch: An imperative style, high-performance deep learning library,\" "
        "Advances in Neural Information Processing Systems 32 (NeurIPS), 2019.",
    ]),
]


# ---------------------------------------------------------------- 產生
def build():
    d = docx.Document(TEMPLATE)
    body = d.element.body

    # 封面：勾選類別
    for p in d.paragraphs[:4]:
        for r in p.runs:
            if "□大會專題類" in r.text:
                r.text = r.text.replace("□大會專題類", "■大會專題類")
    joined = "".join(r.text for r in d.paragraphs[2].runs)
    if "■大會專題類" not in joined:      # 字被拆在不同 run：直接改第一個 □
        for r in d.paragraphs[2].runs:
            if "□" in r.text:
                r.text = r.text.replace("□", "■", 1)
                break

    # 封面表格
    t = d.tables[0]

    def fill(cell, label, value):
        p = cell.paragraphs[0]
        for r in p.runs[1:]:
            r._element.getparent().remove(r._element)
        p.runs[0].text = label
        run = p.add_run(value)
        set_font(run, 12)
        rpr0 = p.runs[0]._element.rPr
        if rpr0 is not None:
            run._element.insert(0, copy.deepcopy(rpr0))
            set_font(run, 12)

    fill(t.cell(0, 0), "作品名稱：", TITLE)
    fill(t.cell(0, 1), "參賽學校：", SCHOOL)
    fill(t.cell(1, 0), "組別：", f"{DIVISION}組")
    # 摘要
    c = t.cell(3, 0)
    p = c.add_paragraph()
    add_runs(p, ABSTRACT, 12)
    fmt(p, indent=True, line=1.3)

    # 章節：找到範本的 Heading 1
    heads = [p for p in d.paragraphs if p.style.name == "Heading 1"]
    for h in heads:                      # 刪掉範本裡空白的 Heading 1（不然目錄會多出空行）
        if not h.text.strip():
            h._element.getparent().remove(h._element)
    heads = {p.text.strip()[:2]: p for p in d.paragraphs if p.style.name == "Heading 1" and p.text.strip()}

    for key, blocks in SECTIONS.items():
        anchor = heads[key]._element
        start = len(body)
        for b in blocks:
            emit(d, b)
        new = list(body)[start - 1:-1] if body[-1].tag == qn("w:sectPr") else list(body)[start:]
        new = [e for e in new if e.tag != qn("w:sectPr")]
        new = new[: len(new)]
        for e in new:
            anchor.addnext(e)
            anchor = e

    # 打開時更新目錄頁碼
    st = d.settings.element
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")
    st.append(uf)
    d.save(OUT)
    print("存到", OUT, f"｜圖 {n_fig[0]} 張、表 {n_tab[0]} 個｜摘要 {len(ABSTRACT)} 字（含標點與空白）")


def emit(d, b):
    kind = b[0]
    if kind in ("h2", "h3"):
        p = d.add_paragraph(style="Heading 2" if kind == "h2" else "Heading 3")
        add_runs(p, b[1], 13 if kind == "h2" else 12, bold=True)
        fmt(p, indent=False, align=WD_ALIGN_PARAGRAPH.LEFT, before=8, after=4, line=1.2)
        p.paragraph_format.keep_with_next = True
    elif kind == "p":
        p = d.add_paragraph()
        add_runs(p, b[1], 12)
        fmt(p)
    elif kind in ("list", "ref"):
        for item in b[1]:
            p = d.add_paragraph()
            add_runs(p, item, 12 if kind == "list" else 11)
            fmt(p, indent=False, left=0.85 if kind == "list" else 0.9, hanging=0.6 if kind == "list" else 0.9,
                line=1.4 if kind == "list" else 1.2, after=3)
    elif kind == "fig":
        _, path, width, cap = b
        n_fig[0] += 1
        p = d.add_paragraph()
        p.add_run().add_picture(path, width=Cm(width))
        fmt(p, indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, before=6, after=2, line=1.0)
        p.paragraph_format.keep_with_next = True
        c = d.add_paragraph()
        add_runs(c, f"圖 {n_fig[0]}、{cap}", 10.5)
        fmt(c, indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, after=8, line=1.2)
    elif kind == "table":
        _, cap, head, rows, widths = b
        n_tab[0] += 1
        c = d.add_paragraph()
        add_runs(c, f"表 {n_tab[0]}、{cap}", 10.5, bold=True)
        fmt(c, indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, before=6, after=3, line=1.2)
        c.paragraph_format.keep_with_next = True
        t = d.add_table(rows=1 + len(rows), cols=len(head))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        cell_borders(t)
        for i, row in enumerate([head] + rows):
            for j, txt in enumerate(row):
                cell = t.cell(i, j)
                cell.width = Cm(widths[j])
                p = cell.paragraphs[0]
                bold = i == 0 or (row[0].startswith("隨機森林：兩段式") or row[0].startswith("S01＋S02（最終版）")
                                  or row[0].startswith("本作品") or row[0].startswith("期末考"))
                add_runs(p, txt, 10.5, bold=bold)
                fmt(p, indent=False, align=WD_ALIGN_PARAGRAPH.CENTER if j else WD_ALIGN_PARAGRAPH.LEFT,
                    after=0, line=1.15)
                if i == 0:
                    shade(cell)
        for j, w in enumerate(widths):
            for cell in t.columns[j].cells:
                cell.width = Cm(w)
        sp = d.add_paragraph()
        fmt(sp, indent=False, after=2, line=1.0)


if __name__ == "__main__":
    build()
