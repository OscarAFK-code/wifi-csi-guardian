"""
daily_report.py — 給家屬的作息報告（W4-3）

分工（比喻：統計是會計，LLM 是秘書）：
  daily_stats.py 算數字、判斷「和平常不同」（固定規則）→ LLM 只把這些事實寫成 150～250 字白話
  → 程式檢查：報告裡每個數字都要在統計 JSON 裡找得到、不能出現疾病／情緒／醫療建議的字眼、長度合理
  → 任何一項不通過、沒網路、沒金鑰、沒裝套件 → 自動改用規則版範本（一定產生得出來）
  → 最後固定加上免責聲明 ENDING

LLM：Anthropic Claude（競賽規定允許的供應商之一），用官方 SDK `anthropic`。
  金鑰只從環境變數讀（ANTHROPIC_API_KEY，或 `ant auth login` 的登入），不寫進程式或 git。
  沒裝套件時：pip install anthropic -c <(pip freeze)   ← 用目前版本當 constraints，不動到 ESP-IDF 的套件
  模型預設 claude-opus-5-5，可用環境變數 REPORT_MODEL 換。

用法：
  python app/daily_report.py --source simulated --last               # 最新一天（有金鑰用 LLM，沒有用範本）
  python app/daily_report.py --source simulated --date 2026-12-18 --llm none   # 強制規則版
  python app/daily_report.py --source simulated --check 5            # 抽查 5 天 → results/finals/llm_report_check.md
"""
import argparse
import inspect
import json
import math
import os
import re
import sys
import time
from datetime import date as Date
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from daily_stats import TZ, available_dates, daily_stats  # noqa: E402
from event_store import ROOT, SOURCES, connect  # noqa: E402

ENDING = "本報告僅依浴室使用紀錄整理，不構成醫療判斷；如有疑慮請直接聯絡長者。"
MODEL = os.environ.get("REPORT_MODEL", "claude-opus-5-5")
LEN_MIN, LEN_MAX = 140, 260          # 要求 150～250 字，檢查時前後各留 10 字的彈性

# 不准出現的字眼：疾病、症狀、情緒心理、醫療建議（報告只能描述「浴室使用紀錄」）
BANNED = ["疾病", "病", "症", "診斷", "失智", "憂鬱", "焦慮", "情緒", "心情", "心理", "孤單", "寂寞",
          "健康狀況", "身體不適", "不舒服", "攝護腺", "前列腺", "泌尿", "便秘", "腹瀉", "頻尿", "失眠",
          "藥", "就醫", "看醫生", "醫師", "醫生", "門診", "檢查身體", "治療", "危險", "緊急"]

SYSTEM = """你是幫家屬整理「長輩浴室使用紀錄」的助理。使用者會給你一份 JSON，是程式從感測紀錄算出來的事實。
請把它改寫成給家屬看的繁體中文白話摘要。規則：
1. 只能使用 JSON 裡出現的數字並原樣照抄（小數可以四捨五入到整數）；不要自己計算倍數、百分比或差值，不要寫 JSON 沒有的時間或日期。
2. 不要新增 JSON 沒有的事實，也不要猜測原因。
3. 不要推論疾病、症狀、健康、情緒或心理狀態，不要出現任何病名。
4. 不要給醫療建議（例如就醫、檢查、吃藥）。需要留意的地方，只能建議家屬「打電話關心」或「直接問問長輩」。
5. flags 是程式依固定規則判斷出的「和平常不同」，每一項都要提到；flags 是空的就說今天的使用情形和平常差不多。
6. 寫成一段 150～250 字，不要標題、條列、表情符號，也不要寫免責聲明（系統會自動加在最後）。
7. 語氣平實溫和，不誇大、不嚇人。
8. 所有數字一律寫成阿拉伯數字（例如 3 次、40.6 分鐘），不要寫成中文數字。"""


# ---------------- 事實與數字檢查 ----------------
def facts(stats):
    """交給 LLM 的事實（不含每次進出的清單，避免它逐條抄時間）"""
    keep = ["date", "night_window", "visits", "total_minutes", "avg_minutes", "longest_minutes", "longest_start",
            "night_visits", "fall_alerts", "fall_alert_times", "fall_alerts_false", "lying_minutes",
            "unavailable_minutes", "baseline", "flags"]
    f = {k: stats[k] for k in keep if k in stats}
    f["flags"] = [x["text"] for x in stats.get("flags", [])]
    return f


def _numbers_in(obj, out):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        for m in re.findall(r"\d+(?:\.\d+)?", obj):
            out.add(float(m))
    elif isinstance(obj, dict):
        for v in obj.values():
            _numbers_in(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _numbers_in(v, out)


def allowed_numbers(f):
    """事實裡的每個數字，加上「口語上算同一個數」的寫法：40.6 → 40.6、41（四捨五入）、40（無條件捨去）。
    寬鬆一點 = 少一些不必要的退回範本；太寬 = 可能放過 LLM 自己算出來的數字。這裡只放寬到整數這一層"""
    base = set()
    _numbers_in(f, base)
    ok = set(base)
    for x in base:
        ok |= {round(x, 1), float(round(x)), float(math.floor(x)), float(math.ceil(x))}
    return ok


ZH_DIGIT = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _zh_to_int(s):
    """一～九十九的中文數字（「十二」「二十」「兩」）"""
    if "十" in s:
        a, _, b = s.partition("十")
        return (ZH_DIGIT.get(a, 1) if a else 1) * 10 + (ZH_DIGIT.get(b, 0) if b else 0)
    return ZH_DIGIT.get(s)


def numbers_in_text(text):
    """報告裡的數字：阿拉伯數字（含小數、時間的時和分），以及接在量詞前的中文數字（三次、十分鐘、兩倍）"""
    nums = [float(m) for m in re.findall(r"\d+(?:\.\d+)?", text)]
    for m in re.findall(r"([一二兩三四五六七八九十]{1,3})(?=\s*(?:次|分鐘|小時|倍|天))", text):
        v = _zh_to_int(m)
        if v is not None:
            nums.append(float(v))
    return nums


# 允許的中文數字用語（不是數量）；其他任何中文數字一律退回範本（預設拒絕，避免繞過數字檢查）
ZH_NUM_OK = ["最長的一次", "最長一次", "每一次", "這一次", "上一次", "下一次", "一下", "一些", "一樣", "一起", "一直", "一般", "一切", "一向", "一同", "一共", "一整天", "半夜", "萬一"]
ZH_NUM_CHARS = re.compile(r"[零〇一二兩三四五六七八九十百千萬半壹貳參肆伍陸柒捌玖拾]")


def stray_zh_numerals(text):
    """去掉允許的用語後，還剩下的中文數字字元"""
    for w in ZH_NUM_OK:
        text = text.replace(w, "")
    return sorted(set(ZH_NUM_CHARS.findall(text)))


def validate(body, stats):
    """回傳問題清單；空的 = 通過"""
    problems = []
    zh = stray_zh_numerals(body)
    if zh:
        problems.append("用了中文數字（要用阿拉伯數字才能檢查）：" + "".join(zh))
    ok = allowed_numbers(facts(stats))
    bad = sorted({n for n in numbers_in_text(body) if n not in ok})
    if bad:
        problems.append("出現統計裡沒有的數字：" + "、".join(f"{x:g}" for x in bad))
    hit = [w for w in BANNED if w in body]
    if hit:
        problems.append("出現不允許的字眼：" + "、".join(hit))
    n = len(re.sub(r"\s", "", body))
    if not LEN_MIN <= n <= LEN_MAX:
        problems.append(f"長度 {n} 字（要 {LEN_MIN}～{LEN_MAX}）")
    if ENDING[:8] in body:
        problems.append("自己寫了免責聲明")
    for fl in stats.get("flags", []):          # 每個標記的關鍵數字都要被提到
        key = re.findall(r"\d+(?:\.\d+)?", fl["text"])
        if key and not any(float(k) in set(numbers_in_text(body)) or float(round(float(k))) in set(numbers_in_text(body))
                           for k in key[:1]):
            problems.append(f"漏掉標記：{fl['text']}")
    return problems


RETRIES = 2      # 檢查沒過最多再請模型重寫幾次


def feedback(body, problems):
    """把檢查結果寫成模型改得動的具體說明：哪個中文數字用在哪裡、要刪掉幾個字"""
    out = []
    for p in problems:
        if p.startswith("用了中文數字"):
            t = body
            for w in ZH_NUM_OK:
                t = t.replace(w, "□" * len(w))
            spots = sorted({body[max(0, m.start() - 3):m.end() + 3] for m in ZH_NUM_CHARS.finditer(t)})
            out.append(p + "。出現在：「" + "」「".join(spots) + "」。數量一律改阿拉伯數字，不是數量的用語換個說法（例如「一共」→「合計」）")
        elif p.startswith("長度"):
            n = len(re.sub(r"\s", "", body))
            out.append(p + f"。請刪短到 200 字左右（至少刪掉 {max(n - 230, 10)} 字），合併重複的句子" if n > LEN_MAX
                       else p + "。請補充到 180 字左右")
        else:
            out.append(p)
    return out


def source_label(stats):
    """報告開頭的標示：看這一天的事件實際來自哪裡（「全部紀錄」時一天可能混合）"""
    src = set(stats.get("sources") or [stats.get("source")])
    return "【模擬資料】" if "simulated" in src else ("【重播展示】" if "replay" in src else "")


# ---------------- 規則版範本（一定產生得出來） ----------------
def template(stats):
    s, b = stats, stats.get("baseline")
    if not s.get("has_data"):
        return f"{s['date']} 沒有浴室使用紀錄（設備可能沒有開啟），無法整理今天的作息。"
    parts = [f"{s['date']} 長輩進出浴室 {s['visits']} 次，合計約 {s['total_minutes']:g} 分鐘，"
             f"平均每次 {s['avg_minutes']:g} 分鐘"]
    if s["longest_start"]:
        parts[-1] += f"，最長一次 {s['longest_minutes']:g} 分鐘（{s['longest_start']} 開始）"
    parts[-1] += "。"
    parts.append(f"夜間（{s['night_window']}）進出 {s['night_visits']} 次。")
    if b:
        parts.append(f"前 {b['days']} 天平均每天 {b['visits']:g} 次、最長一次約 {b['longest_minutes']:g} 分鐘。")
    fl = s.get("flags", [])
    if fl:
        parts.append("和平常不同的地方：" + "；".join(f["text"] for f in fl) + "。建議撥個電話關心一下。")
    else:
        parts.append("今天的使用情形和平常差不多。")
    return "".join(parts)


# ---------------- LLM ----------------
def claude_llm(system, user, api_key=None, model=None):
    """呼叫 Claude 一次；任何錯誤往外丟，由 generate() 改用範本。
    api_key 沒給：SDK 自己找（ANTHROPIC_API_KEY 或 `ant auth login`）；給了：用儀表板設定頁貼的金鑰"""
    import anthropic
    client = anthropic.Anthropic(timeout=45.0, max_retries=1, **({"api_key": api_key} if api_key else {}))
    model = model or MODEL
    kw = dict(model=model, max_tokens=4000, system=system, output_config={"effort": "low"},
              messages=[{"role": "user", "content": user}])
    # 伺服器端備援：主模型拒答時，API 自動改用其他模型重跑同一個請求（較新的 SDK 才有這個參數；舊版就不用）
    if "fallbacks" in inspect.signature(client.beta.messages.create).parameters:
        r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    else:
        r = client.messages.create(**kw)
    if r.stop_reason == "refusal":
        raise RuntimeError("模型拒絕回答")
    if r.stop_reason == "max_tokens":
        raise RuntimeError("輸出被截斷")
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    if not text:
        raise RuntimeError("沒有文字輸出")
    return text, getattr(r, "model", model)


def get_llm(mode, settings_path=None):
    """mode：auto（儀表板設定頁有設定就用它；沒有就試 anthropic SDK）／anthropic（一定要用）／none（只用範本）"""
    if mode == "none":
        return None
    import llm_settings
    cfg = llm_settings.load(settings_path or llm_settings.PATH)
    if cfg:
        llm = llm_settings.make_llm(cfg)
        if llm is not None:
            return llm
    try:
        import anthropic  # noqa: F401
    except ImportError:
        if mode == "anthropic":
            raise
        return None
    return claude_llm


FAIL = "LLM 失敗"          # problems 以這個開頭＝這次沒連上（暫時的）；網頁也看這個字串


def llm_failed(rep):
    """這份報告是不是因為 LLM 連不上／出錯才退回範本（暫時的失敗，不能快取，下次要重試）"""
    return any(str(p).startswith(FAIL) for p in rep.get("problems") or [])


def generate(stats, llm=None):
    """回傳 dict(text, body, method, model, problems)。llm(system, user) -> (text, model)"""
    label = source_label(stats)
    problems, model = [], None
    body = None
    if llm is not None and stats.get("has_data"):
        user = "以下是今天的浴室使用統計（JSON）：\n" + json.dumps(facts(stats), ensure_ascii=False, indent=1)
        try:
            base = user
            for attempt in range(RETRIES + 1):  # 檢查沒過：把具體問題回饋給模型重寫（數字、長度、用字的規則不放寬）
                out, model = llm(SYSTEM, user)
                out = out.replace("\n", "").strip()
                problems = validate(out, stats)
                if not problems:
                    body = out
                    break
                user = base + "\n\n上一版沒有通過檢查，請改正後整段重寫（只輸出摘要本身）：\n- " + "\n- ".join(feedback(out, problems)) \
                    + "\n上一版：" + out
        except Exception as e:  # noqa: BLE001 — 沒網路、沒金鑰、逾時、拒答都一樣：改用範本
            problems = [f"{FAIL}：{type(e).__name__}: {str(e)[:120]}"]
    method = "llm" if body is not None else "template"
    if body is None:
        body = template(stats)
    return {"text": f"{label}{body}{ENDING}", "body": body, "label": label, "ending": ENDING,
            "method": method, "model": model, "problems": problems}


def get_report(con, stats, llm_mode="auto", refresh=False, llm=None, store=True):
    """有快取就用快取（同一天只叫一次 LLM）；今天的即時資料一直在變，不快取。llm 給了就直接用（儀表板）。
    LLM 連不上（llm_failed）的結果不存：存了之後就再也不會重試。store=False：這次刻意沒叫 LLM（例如剛失敗、
    還在等待），也不存。舊版存進去的失敗結果當作沒有快取。"""
    today = datetime.now(TZ).date().isoformat()
    cacheable = stats["date"] != today
    if cacheable and not refresh:
        r = con.execute("SELECT * FROM reports WHERE date=? AND source=?", (stats["date"], stats["source"])).fetchone()
        if r is not None and llm_failed({"problems": json.loads(r["problems"] or "[]")}):
            r = None
        if r is not None:
            label = source_label(stats)
            body = r["text"][len(label):] if r["text"].startswith(label) else r["text"]
            body = body[:-len(ENDING)] if body.endswith(ENDING) else body
            return {"text": r["text"], "body": body, "label": label, "ending": ENDING, "method": r["method"],
                    "model": r["model"], "problems": json.loads(r["problems"] or "[]"), "cached": True}
    rep = generate(stats, llm if llm is not None else get_llm(llm_mode))
    if cacheable and store and not llm_failed(rep):
        con.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?,?,?,?,?)",
                    (stats["date"], stats["source"], rep["text"], rep["method"], rep["model"],
                     json.dumps(rep["problems"], ensure_ascii=False), time.time()))
        con.commit()
    return {**rep, "cached": False}


# ---------------- 抽查（驗收：results/finals/llm_report_check.md） ----------------
def check(con, source, n, llm_mode):
    ds = available_dates(con, source)[-n:]
    llm = get_llm(llm_mode)
    rows = []
    for d in ds:
        st = daily_stats(con, d, source)
        rep = generate(st, llm)
        rows.append((st, rep))
        print(f"{d}｜{rep['method']}｜{'；'.join(rep['problems']) or '通過'}")
    out = os.path.join(ROOT, "results", "finals", "llm_report_check.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    n_llm = sum(r["method"] == "llm" for _, r in rows)
    with open(out, "w", encoding="utf-8") as f:
        f.write("# LLM 作息報告抽查（W4 驗收）\n\n")
        f.write(f"> 決賽補充實驗，非期末測試。資料來源：**{SOURCES[source]}**（`app/simulate_week.py`，不是真實量測）。\n")
        f.write(f"> 產生時間 {datetime.now(TZ):%Y-%m-%d %H:%M}｜LLM：{MODEL if llm else '未使用（沒有安裝 anthropic 或指定 --llm none）'}"
                f"｜{len(rows)} 天中 {n_llm} 天用 LLM、{len(rows) - n_llm} 天退回規則版範本\n\n")
        if n_llm == 0:
            f.write("> ⚠ **這一版還沒有 LLM 的實際輸出**（這台電腦沒有設定金鑰，全部退回規則版範本）。"
                    "驗收要在設定 `ANTHROPIC_API_KEY` 的電腦上重跑：`python app/daily_report.py --source simulated --check 5`\n\n")
        f.write("每一篇都經過程式檢查（數字都在統計裡、沒有疾病／情緒／醫療字眼、長度、標記都有提到）；"
                "最後一欄請組員人工確認語氣與正確性後打勾。\n\n")
        for st, rep in rows:
            f.write(f"## {st['date']}\n\n")
            f.write(f"- 產生方式：{'LLM（' + str(rep['model']) + '）' if rep['method'] == 'llm' else '規則版範本'}\n")
            f.write(f"- 程式檢查：{'；'.join(rep['problems']) if rep['problems'] else '通過'}\n")
            f.write(f"- 規則標記：{'；'.join(x['text'] for x in st['flags']) or '無'}\n\n")
            f.write(f"> {rep['text']}\n\n")
            f.write("- [ ] 人工確認：數字正確、沒有推論健康或情緒、語氣適合給家屬（確認人：＿＿）\n\n")
    print(f"→ {os.path.relpath(out, ROOT)}")


def main():
    ap = argparse.ArgumentParser(description="給家屬的作息報告（LLM + 數字檢查 + 規則版備援）")
    ap.add_argument("--db", default=None)
    ap.add_argument("--source", default="simulated", choices=list(SOURCES))
    ap.add_argument("--date")
    ap.add_argument("--last", action="store_true")
    ap.add_argument("--llm", default="auto", choices=["auto", "anthropic", "none"])
    ap.add_argument("--check", type=int, default=0, help="抽查最近 N 天，寫 results/finals/llm_report_check.md")
    a = ap.parse_args()
    con = connect(a.db) if a.db else connect()
    if a.check:
        return check(con, a.source, a.check, a.llm)
    if a.last or not a.date:
        ds = available_dates(con, a.source)
        d = ds[-1] if (a.last and ds) else (Date.fromisoformat(a.date) if a.date else datetime.now(TZ).date())
    else:
        d = Date.fromisoformat(a.date)
    st = daily_stats(con, d, a.source)
    rep = generate(st, get_llm(a.llm))
    print(rep["text"])
    print(f"\n（{rep['method']}{'，' + str(rep['model']) if rep['model'] else ''}"
          f"{'｜退回範本原因：' + '；'.join(rep['problems']) if rep['problems'] else ''}）")


if __name__ == "__main__":
    main()
