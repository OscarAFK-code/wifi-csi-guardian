# 產生專業版海報 poster_pro.html（A1 比例 1414×2000）
import pathlib
here = pathlib.Path(__file__).parent
iso_script = (here / 'iso_figure.js.html').read_text()

NAVY, TEAL, ORANGE, GRAY, INK = '#1d2b45', '#17807f', '#d9742b', '#9aa3b2', '#2a3140'

# ---------- 圖 3：兩段式偵測流程（決策式） ----------
def t(x, y, s, size=13, w=400, fill=NAVY, anchor='middle'):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="{anchor}">{s}</text>'

def box(x, y, w, h, title, subs=(), stroke=NAVY, fill='#fff', tcol=NAVY):
    s = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
    n = 1 + len(subs)
    top = y + h / 2 - (n - 1) * 8 + 5
    s += t(x + w / 2, top, title, 14, 700, tcol)
    for i, sub in enumerate(subs):
        s += t(x + w / 2, top + 17 * (i + 1), sub, 12, 400, '#5b6475')
    return s

def dia(cx, cy, w, h, l1, l2, stroke=NAVY):
    return (f'<polygon points="{cx},{cy-h/2} {cx+w/2},{cy} {cx},{cy+h/2} {cx-w/2},{cy}" fill="#fff" stroke="{stroke}" stroke-width="1.8"/>'
            + t(cx, cy - 3, l1, 13.5, 700) + t(cx, cy + 15, l2, 13.5, 700))

def arr(x1, y1, x2, y2):
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{NAVY}" stroke-width="1.5" marker-end="url(#ah)"/>'

cx = 268
f = ''
f += box(cx - 130, 0, 260, 46, 'ESP32 擷取 CSI', ['HT-LTF 原始 int8，88.6 筆/秒'])
f += arr(cx, 46, cx, 64)
f += box(cx - 130, 64, 260, 44, '計算動作指數', ['相對靜止基準的倍數'])
f += arr(cx, 108, cx, 126)
f += dia(cx, 172, 200, 92, '動作尖峰', '＞ 基準 3.5 倍？')
f += arr(cx - 100, 172, 114, 172) + t(cx - 118, 164, '否', 13, 700, '#5b6475')
f += box(0, 150, 112, 44, '繼續監測', [], stroke=GRAY, fill='#f4f5f7')
f += arr(cx, 218, cx, 242) + t(cx + 12, 235, '是', 13, 700, '#5b6475', 'start')
f += box(cx - 130, 242, 260, 60, '擷取 33 維特徵', ['尖峰前 4 秒、尖峰、尖峰後 2.5–7.5 秒、', '子載波形狀'])
f += arr(cx, 302, cx, 320)
f += dia(cx, 366, 200, 92, 'Random Forest', '判定為跌倒？', TEAL)
f += arr(cx - 100, 366, 114, 366) + t(cx - 118, 358, '否', 13, 700, '#5b6475')
f += box(0, 336, 112, 62, '排除', ['快速坐下、彎腰', '蹲下、坐地'], stroke=GRAY, fill='#f4f5f7')
f += arr(cx, 412, cx, 436) + t(cx + 12, 429, '是', 13, 700, '#5b6475', 'start')
f += box(cx - 130, 436, 260, 46, '發出警報', ['畫面轉紅＋語音（Telegram 可選）'], stroke=ORANGE, fill='#fdf1e7', tcol='#a4521a')
for y1, y2, lab in [(126, 218, '第一段'), (320, 412, '第二段')]:
    f += f'<path d="M{cx+112},{y1} h7 v{y2-y1} h-7" fill="none" stroke="{TEAL}" stroke-width="1.4"/>'
    f += t(cx + 126, (y1 + y2) / 2 - 2, lab, 12.5, 700, TEAL, 'start')
    f += t(cx + 126, (y1 + y2) / 2 + 14, '候選' if lab == '第一段' else '確認', 12.5, 400, TEAL, 'start')
flow_svg = (f'<svg viewBox="0 -2 440 488" style="width:100%"><defs><marker id="ah" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
            f'<path d="M0,0L8,4L0,8z" fill="{NAVY}"/></marker></defs>{f}</svg>')

# ---------- 圖 2：跌倒 vs 快速坐下 ----------
def panel(x0, title, vals, vmax, unit_note):
    s = t(x0 + 95, 16, title, 13, 700)
    base, hmax = 168, 120
    s += f'<line x1="{x0+10}" y1="{base}" x2="{x0+180}" y2="{base}" stroke="{NAVY}" stroke-width="1.2"/>'
    for i, (lab, v, col) in enumerate(vals):
        h = hmax * v / vmax
        bx = x0 + 30 + i * 80
        s += f'<rect x="{bx}" y="{base-h}" width="50" height="{h}" fill="{col}"/>'
        s += t(bx + 25, base - h - 6, f'{v:.2f}×' if v < 10 else f'{v:.1f}×', 13, 700, INK)
        s += t(bx + 25, base + 17, lab, 12.5, 400, INK)
    s += t(x0 + 95, base + 36, unit_note, 11.5, 400, '#6b7385')
    return s
g = panel(0, '倒下瞬間的尖峰', [('跌倒', 13.6, ORANGE), ('快速坐下', 18.4, GRAY)], 20, 'AUC＝0.54，幾乎無法區分')
g += f'<line x1="205" y1="10" x2="205" y2="200" stroke="#d5d9e0"/>'
g += panel(215, '倒下之後的動作指數', [('跌倒', 1.00, ORANGE), ('快速坐下', 3.55, GRAY)], 4, '跌倒後躺著不動，回到基準')
obs_svg = f'<svg viewBox="0 0 420 212" style="width:100%">{g}</svg>'

# ---------- 圖 4：不同評估方式的 F1 ----------
rows = [('開發集 S01 留一人', 0.74, GRAY, '樂觀估計'), ('合併資料 留一人', 0.53, GRAY, '未見過的受試者'),
        ('跨時段（兩次）', (0.32, 0.49), GRAY, '換時段，尺度改變'), ('期末測試', 0.67, NAVY, '凍結後才錄製')]
x0, W = 132, 230
h = ''
for k in range(5):
    gx = x0 + W * k / 4
    h += f'<line x1="{gx}" y1="4" x2="{gx}" y2="164" stroke="#e3e6eb"/>' + t(gx, 180, f'{k/4:.2f}', 11, 400, '#6b7385')
for i, (lab, v, col, note) in enumerate(rows):
    y = 10 + i * 40
    h += t(x0 - 8, y + 14, lab, 12.5, 400, INK, 'end') + t(x0 - 8, y + 29, note, 10.5, 400, '#8a92a1', 'end')
    vs = v if isinstance(v, tuple) else (v,)
    for j, vv in enumerate(vs):
        bh = 22 / len(vs)
        h += f'<rect x="{x0}" y="{y+2+j*(bh+1)}" width="{W*vv}" height="{bh-1}" fill="{col}"/>'
        h += t(x0 + W * vv + 5, y + 2 + j * (bh + 1) + bh / 2 + 4, f'{vv:.2f}', 12, 700, INK, 'start')
f1_svg = f'<svg viewBox="0 0 420 188" style="width:100%">{h}</svg>'

html = f'''<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><title>基於 WiFi CSI 之無鏡頭浴室跌倒偵測系統｜專題海報</title>
<link rel="stylesheet" href="fonts/400.css"><link rel="stylesheet" href="fonts/700.css">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#6b7280;font-family:"Noto Sans TC","Source Han Sans TC","思源黑體","PingFang TC","Microsoft JhengHei",sans-serif;color:{INK}}}
.poster{{width:1414px;height:2000px;margin:0 auto;background:#fff;position:relative;overflow:hidden}}
header{{padding:40px 52px 0}}
.kick{{font-size:15px;color:{TEAL};font-weight:700;letter-spacing:.5px}}
h1{{font-size:56px;line-height:1.2;color:{NAVY};margin:10px 0 6px;font-weight:700}}
.en{{font-size:19px;color:#4a5466;line-height:1.4}}
.au{{margin-top:16px;font-size:17px;line-height:1.7;color:{INK}}}
.au b{{color:{NAVY}}}
.au span{{color:#6b7385;margin:0 10px}}
.rule{{margin:20px 52px 0;border-top:4px solid {NAVY};border-bottom:1px solid {NAVY};height:7px}}
.cols{{display:flex;gap:36px;padding:24px 52px 0}}
.col{{flex:1;display:flex;flex-direction:column;gap:26px;min-width:0}}
h2{{font-size:23px;color:{NAVY};border-bottom:1.5px solid {NAVY};padding-bottom:4px;margin-bottom:9px;font-weight:700}}
h2 .n{{color:{TEAL};margin-right:8px}}
p,li{{font-size:16px;line-height:1.7;text-align:justify}}
p+p{{margin-top:6px}}
ul,ol{{padding-left:20px}}
li+li{{margin-top:3px}}
strong{{color:{NAVY};font-weight:700}}
figure{{margin-top:8px}}
figcaption{{font-size:13.5px;color:#5b6475;margin-top:4px;line-height:1.5}}
figcaption b,.tcap b{{color:{NAVY}}}
.tcap{{font-size:13.5px;color:#5b6475;margin:8px 0 3px}}
table{{width:100%;border-collapse:collapse;font-size:14.5px}}
thead th{{border-top:2px solid {NAVY};border-bottom:1px solid {NAVY};padding:5px 6px;font-weight:700;color:{NAVY};text-align:center}}
td{{padding:5px 6px;text-align:center;border-bottom:1px solid #e1e4e9}}
tbody tr:last-child td{{border-bottom:2px solid {NAVY}}}
td:first-child,th:first-child{{text-align:left}}
.t1 td:first-child{{white-space:nowrap}}
tr.best td{{font-weight:700;color:{NAVY};background:#eef5f5}}
.kv td:first-child{{color:#5b6475;width:34%}}
.kv td{{text-align:left}}
.call{{border-left:3px solid {TEAL};padding:4px 0 4px 12px;margin-top:8px;font-size:16px;line-height:1.65;color:{NAVY}}}
footer{{position:absolute;left:52px;right:52px;bottom:26px;border-top:1.5px solid {NAVY};padding-top:12px;display:flex;align-items:center;gap:22px;font-size:13px;color:#5b6475}}
footer .sp{{flex:1}}
.qr{{display:flex;align-items:center;gap:8px}}
.qr i{{width:64px;height:64px;border:1.2px dashed {GRAY};display:flex;align-items:center;justify-content:center;font-style:normal;font-size:12px;color:{GRAY}}}
</style></head><body>
<div class="poster">
<header>
  <div class="kick">2026 全國 AI 專題創意競賽　大會專題類・資電領域組</div>
  <h1>基於 WiFi CSI 之無鏡頭浴室跌倒偵測系統</h1>
  <div class="en">Camera-free Fall Detection in Bathrooms Using WiFi CSI on ESP32 with a Two-stage Random Forest Classifier</div>
  <div class="au"><b>潘鑫哲、吳昕睿、鄧崑巖、顏家駿、謝侑均</b><span>|</span>參賽隊伍：弄倒輝達人</div>
</header>
<div class="rule"></div>
<div class="cols">

<!-- ===== 第一欄 ===== -->
<div class="col">
  <section><h2><span class="n">1</span>研究動機</h2>
    <p>浴室是長者最容易跌倒的地點之一，卻也是最不適合安裝攝影機的空間。穿戴式裝置在洗澡時通常會被取下，緊急按鈕則需要當事人仍有意識才能使用。</p>
    <p>本研究的目標是建立一套<strong>不需影像、不需配戴</strong>的偵測系統，在跌倒發生後自動發出警報。</p></section>

  <section><h2><span class="n">2</span>感測原理</h2>
    <p>人體在空間中移動會改變 WiFi 訊號的傳播路徑。通道狀態資訊（Channel State Information, CSI）記錄每個子載波的振幅與相位，可用來推估環境中的動作，且不包含任何影像內容。系統僅使用兩片 ESP32 開發板，分別作為發射端與接收端。</p></section>

  <section><h2><span class="n">3</span>系統配置</h2>
    <figure><svg id="iso" viewBox="60 25 440 330" style="width:100%;height:320px"></svg>
    <figcaption><b>圖 1</b>　浴室場域配置。發射端（TX）與接收端（RX）分置浴室兩側；虛線為訊號路徑，橘色為跌倒後躺地的位置示意。</figcaption></figure></section>

  <section><h2><span class="n">4</span>韌體設計</h2>
    <p>官方範例在實際浴室中每秒僅取得 69 筆資料、遺失率 24%，原因是序列埠頻寬不足與自動增益造成的振幅跳動。我們自行撰寫韌體 csi_recv_custom 解決這兩個問題。</p>
    <div class="tcap"><b>表 1</b>　韌體改良前後比較</div>
    <table class="t1"><thead><tr><th>項目</th><th>官方範例</th><th>csi_recv_custom</th></tr></thead><tbody>
      <tr><td>序列埠</td><td>頻寬塞滿</td><td>1.5 Mbaud，僅 HT-LTF</td></tr>
      <tr><td>增益控制</td><td>增益亂跳</td><td>開機後鎖定</td></tr>
      <tr><td>取樣率</td><td>69 筆/秒</td><td><strong>88.6 筆/秒</strong></td></tr>
      <tr><td>遺失率</td><td>24%</td><td><strong>2.6%</strong></td></tr></tbody></table></section>

  <section><h2><span class="n">5</span>資料蒐集</h2>
    <p>資料於真實浴室錄製。由於浴室內不宜錄影，我們以語音口令引導受試者依時間表動作，時間表即作為標籤。</p>
    <div class="tcap"><b>表 2</b>　資料集概要</div>
    <table class="kv"><tbody>
      <tr><td>受試者</td><td>4 位</td></tr>
      <tr><td>錄製段數／總長</td><td>4 段，共 115.4 分鐘</td></tr>
      <tr><td>模擬跌倒</td><td>48 次（軟墊上進行）</td></tr>
      <tr><td>困難負樣本</td><td>快速坐下、彎腰、蹲下、坐地</td></tr></tbody></table></section>
</div>

<!-- ===== 第二欄 ===== -->
<div class="col">
  <section><h2><span class="n">6</span>關鍵觀察</h2>
    <p>若只看倒下瞬間的動作尖峰，跌倒與快速坐下幾乎無法區分，快速坐下的尖峰甚至更高。兩者真正的差異出現在<strong>倒下之後</strong>：跌倒後受試者躺著不動，動作指數回到基準；快速坐下後身體仍持續活動。</p>
    <figure>{obs_svg}
    <figcaption><b>圖 2</b>　跌倒與快速坐下的動作指數比較（以靜止基準為 1×）。</figcaption></figure></section>

  <section><h2><span class="n">7</span>兩段式偵測方法</h2>
    <p>依據上述觀察，我們將偵測拆成兩段：第一段以動作尖峰篩選候選事件，第二段由 Random Forest 檢視尖峰前後的完整時間窗，判斷是否為跌倒。</p>
    <figure>{flow_svg}
    <figcaption><b>圖 3</b>　偵測流程。33 維特徵涵蓋尖峰前、尖峰、尖峰後三個時間窗與子載波形狀。</figcaption></figure></section>

  <section><h2><span class="n">8</span>評估設計</h2>
    <ul><li>資料依<strong>時段與受試者</strong>切分，避免同一段錄製同時出現在訓練與測試。</li>
    <li>期末測試：以 S01、S02 訓練，<strong>模型凍結後</strong>才錄製 S03、S03b 作為測試（共 12 次跌倒）。</li>
    <li>即時系統以重播真實浴室資料驗證，輸出與離線結果的相關係數為 0.999。</li></ul></section>
</div>

<!-- ===== 第三欄 ===== -->
<div class="col">
  <section><h2><span class="n">9</span>實驗結果</h2>
    <div class="tcap"><b>表 3</b>　期末測試結果（S03＋S03b，12 次跌倒）</div>
    <table><thead><tr><th>方法</th><th>偵測</th><th>誤報/時</th><th>F1</th></tr></thead><tbody>
      <tr><td>規則 A：僅看尖峰</td><td>11/12</td><td>167.6</td><td>0.14</td></tr>
      <tr><td>規則 B：尖峰後靜止</td><td>2/12</td><td>5.7</td><td>0.25</td></tr>
      <tr><td>1D-CNN（兩段式）</td><td>10/12</td><td>90.9</td><td>0.11</td></tr>
      <tr class="best"><td>Random Forest（兩段式）</td><td>7/12</td><td>5.7</td><td>0.67</td></tr></tbody></table>
    <figure style="margin-top:14px">{f1_svg}
    <figcaption><b>圖 4</b>　Random Forest 兩段式模型在不同評估方式下的 F1。</figcaption></figure></section>

  <section><h2><span class="n">10</span>討論</h2>
    <ul><li><strong>Random Forest 與 1D-CNN：</strong>兩者召回率相近，但 CNN 的誤報為 Random Forest 的 16 倍。在資料量有限時，結合領域知識的特徵較可靠。</li>
    <li><strong>兩段式的必要性：</strong>在開發集上，兩段式 F1 為 0.74，直接以 2 秒視窗分類只有 0.27。</li>
    <li><strong>活動辨識：</strong>5 類 macro F1 在開發集為 0.49、期末為 0.32；其中「活動」一類穩定在 0.73 以上。</li></ul></section>

  <section><h2><span class="n">11</span>限制</h2>
    <ul><li>受試者為 4 位年輕人，於軟墊上慢速模擬；緩慢倒下的情形僅偵測到 2/5。</li>
    <li>模型學到「站定、倒下、靜止」的模式，走動中跌倒與分段坐倒目前無法偵測。</li>
    <li>所有資料來自同一天、同一浴室、同一擺位；更換場地需重新校正或補收資料。</li>
    <li>誤報率是在困難動作密集的錄製中量測，不代表日常使用的誤報率。</li></ul></section>

  <section><h2><span class="n">12</span>未來工作</h2>
    <ul><li>分級警報：疑似跌倒、持續倒地 30 秒通知家屬、2 分鐘後升級。</li>
    <li>補錄走動中跌倒，並研究資料增強與新場域的快速適應。</li></ul></section>

  <section><h2><span class="n">13</span>結論</h2>
    <div class="call">跌倒與快速坐下的差異不在倒下瞬間，而在倒下之後。依此設計的兩段式 Random Forest，在模型凍結後的期末測試中達到 F1 0.67、每小時誤報 5.7 次。</div></section>
</div>
</div>

<footer>
  <div></div>
  <div class="sp"></div>
  <div class="qr"><i>QR</i>GitHub</div>
  <div class="qr"><i>QR</i>Demo 影片</div>
</footer>
</div>
{iso_script}
</body></html>'''
(here / 'poster_pro.html').write_text(html)
print('written')
