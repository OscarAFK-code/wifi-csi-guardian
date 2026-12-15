"""
build_poster.py — A1 海報（594 × 841 mm，直式）→ 向量 PDF（決賽 W6-1）
  python docs/finals/poster/build_poster.py            # → docs/finals/poster/out/poster_A1.pdf ＋ 預覽 png
需要：pip install playwright segno && python -m playwright install chromium

個資不進 git：隊員姓名、指導老師、影片／說明書連結放在 team.local.json（已在 .gitignore），格式見 team.example.json。
沒有 team.local.json 時用佔位字，QR code 沒有網址時顯示「待補」。
輸出在 out/（不進 git；含姓名）。檢查：只有 1 頁、尺寸 594×841 mm、內容沒有超出版面。
"""
import base64
import html
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "out")
W_MM, H_MM = 594, 841


def qr_svg(url, label):
    if not url:
        return f'<div class="qr qr-missing"><div>QR<br>待補</div><p>{label}</p></div>'
    import segno
    q = segno.make(url, error="m")
    svg = q.svg_inline(scale=10, border=1, dark="#14213d")
    return f'<div class="qr">{svg}<p>{label}</p></div>'


def img_data(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def main():
    team_path = os.path.join(HERE, "team.local.json")
    team = json.load(open(team_path, encoding="utf-8")) if os.path.exists(team_path) else {}
    if not team:
        print("⚠ 沒有 team.local.json：姓名用佔位字（複製 team.example.json 改名後填入）")
    members = "、".join(team.get("members", [])) or "（隊員姓名）"
    sub = {
        "{{ADVISOR}}": html.escape(team.get("advisor", "（指導老師）")),
        "{{MEMBERS}}": html.escape(members),
        "{{QR_GITHUB}}": qr_svg(team.get("github_url", "https://github.com/OscarAFK-code/wifi-csi-guardian"),
                                "GitHub 原始碼"),
        "{{QR_VIDEO}}": qr_svg(team.get("video_url", ""), "展示影片"),
        "{{QR_REPORT}}": qr_svg(team.get("report_url", ""), "作品說明書"),
        "{{FIG_FALL}}": img_data(os.path.join(ROOT, "docs", "report", "fig_fall_vs_sitfast.png")),
        "{{DAILY_USE}}": html.escape(team.get("daily_use_line", "")),
    }
    src = open(os.path.join(HERE, "poster.html"), encoding="utf-8").read()
    for k, v in sub.items():
        src = src.replace(k, v)
    os.makedirs(OUT, exist_ok=True)
    out_html = os.path.join(OUT, "poster.html")
    open(out_html, "w", encoding="utf-8").write(src)

    from playwright.sync_api import sync_playwright
    pdf = os.path.join(OUT, "poster_A1.pdf")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": int(W_MM / 25.4 * 96), "height": int(H_MM / 25.4 * 96)})
        pg.goto("file://" + out_html)
        pg.wait_for_timeout(300)
        over = pg.evaluate("""() => {
            const page = document.querySelector('.page').getBoundingClientRect();
            const bad = [];
            document.querySelectorAll('.page *').forEach(e => { if (e.closest('svg')) return;
              const r = e.getBoundingClientRect();
              if (r.width && (r.bottom > page.bottom + 1 || r.right > page.right + 1)) bad.push(e.className || e.tagName);
            });
            const sec = [...document.querySelectorAll('section')].filter(s => s.scrollHeight > s.clientHeight + 2)
                          .map(s => s.id + ':' + (s.scrollHeight - s.clientHeight));
            return {bad: [...new Set(bad)].slice(0, 10), sec};
        }""")
        pg.pdf(path=pdf, width=f"{W_MM}mm", height=f"{H_MM}mm", print_background=True,
               margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
        pg.screenshot(path=os.path.join(OUT, "poster_preview.png"), full_page=False)
        b.close()
    print(f"→ {os.path.relpath(pdf, ROOT)}")
    if over["bad"] or over["sec"]:
        print(f"⚠ 內容超出版面：{over}")
        return 1
    return check_pdf(pdf)


def check_pdf(pdf):
    import re
    data = open(pdf, "rb").read()
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
    box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    w, h = (float(box.group(1)) * 25.4 / 72, float(box.group(2)) * 25.4 / 72) if box else (0, 0)
    ok = pages == 1 and abs(w - W_MM) < 1 and abs(h - H_MM) < 1
    print(f"{'✓' if ok else '✗'} {pages} 頁、{w:.1f} × {h:.1f} mm（要 1 頁、{W_MM} × {H_MM} mm）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
