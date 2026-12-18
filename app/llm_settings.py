"""
llm_settings.py — 作息報告用哪一個 LLM（儀表板「設定」頁可以改）

設定存在 config/llm.local.json（*.local.json 不進 git；檔案權限 600）。金鑰只存在這台電腦，
API 回傳給網頁時只給最後 4 碼，不會把整把金鑰送回瀏覽器。

可選的供應商（競賽規定：只能用 OpenAI／Anthropic Claude／Google Gemini，或本機的 Llama／Gemma／Phi／Mistral；
禁止中國籍的模型與 API，例如 DeepSeek、Qwen、GLM）：
  anthropic → 官方 SDK `anthropic`（daily_report.claude_llm）
  openai    → https://api.openai.com/v1/chat/completions
  gemini    → https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent
  ollama    → 本機 http://127.0.0.1:11434/api/chat（不需要金鑰）
網址寫死、不能自訂：避免設定頁被拿來把資料送到別的伺服器（包括 OpenAI 相容的中國模型 API）。

展示用金鑰（決賽 demo）：Anthropic 的金鑰以 sk-ant-demo- 開頭時，不打 API，改叫這台電腦上的 Claude Code
（`claude -p`，用 Claude Code 自己登入的帳號），一樣是 Claude 產生報告，只是不需要真的 API 金鑰。
建立：python app/llm_settings.py --demo-key
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import urllib.request

from event_store import ROOT

PATH = os.path.join(ROOT, "config", "llm.local.json")

PROVIDERS = {
    "anthropic": {"label": "Anthropic Claude", "default_model": "claude-opus-5-5", "needs_key": True},
    "openai": {"label": "OpenAI", "default_model": "", "needs_key": True},
    "gemini": {"label": "Google Gemini", "default_model": "", "needs_key": True},
    "ollama": {"label": "本機模型（Ollama）", "default_model": "", "needs_key": False},
}
# 競賽禁止的模型家族（名稱裡出現就拒絕）
BANNED_MODELS = ["deepseek", "qwen", "qwq", "glm", "chatglm", "yi-", "baichuan", "moonshot", "kimi", "minimax",
                 "internlm", "hunyuan", "ernie", "doubao", "spark", "step-", "abab", "sensechat", "codegeex"]
MODEL_RE = re.compile(r"^[A-Za-z0-9._:/\-]{1,100}$")
TIMEOUT = 45
DEMO_PREFIX = "sk-ant-demo-"          # 展示用金鑰：走本機 Claude Code，不打 API
CLAUDE_CODE_TIMEOUT = 120


def is_demo_key(key):
    return str(key or "").startswith(DEMO_PREFIX)


def load(path=PATH):
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if cfg.get("provider") not in PROVIDERS:
        cfg = {}
    return cfg


def public(cfg):
    """給網頁看的設定（金鑰只留最後 4 碼）"""
    key = cfg.get("api_key") or ""
    return {"provider": cfg.get("provider"), "model": cfg.get("model") or "",
            "has_key": bool(key), "key_tail": key[-4:] if len(key) >= 8 else "",
            "providers": [{"id": k, **v} for k, v in PROVIDERS.items()]}


def check_model(model):
    low = model.lower()
    hit = [b for b in BANNED_MODELS if b in low]
    if hit:
        raise ValueError("競賽規定不能使用中國籍的模型（" + "、".join(hit) + "），請換成 Claude、OpenAI、Gemini 或本機的 Llama／Gemma")
    if not MODEL_RE.match(model):
        raise ValueError("模型名稱只能有英文、數字和 . _ : / -")


def save(body, path=PATH):
    """body：provider、model、api_key（空字串＝沿用原本的金鑰）、clear_key"""
    prov = body.get("provider")
    if prov not in PROVIDERS:
        raise ValueError("不支援這個供應商")
    model = str(body.get("model") or PROVIDERS[prov]["default_model"]).strip()
    if not model:
        raise ValueError("請填模型名稱")
    check_model(model)
    old = load(path)
    key = str(body.get("api_key") or "").strip()
    if not key and not body.get("clear_key") and old.get("provider") == prov:
        key = old.get("api_key") or ""
    if PROVIDERS[prov]["needs_key"] and not key:
        raise ValueError("請貼上 API 金鑰")
    if len(key) > 400 or re.search(r"\s", key):
        raise ValueError("金鑰格式不對（不能有空白或換行）")
    cfg = {"provider": prov, "model": model, "api_key": key if PROVIDERS[prov]["needs_key"] else ""}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    return cfg


# ---------------- 各家的呼叫（都回傳 (文字, 模型名稱)，錯誤往外丟） ----------------
def _post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read())


def _openai(cfg):
    def call(system, user):
        r = _post("https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {cfg['api_key']}"},
                  {"model": cfg["model"], "messages": [{"role": "system", "content": system},
                                                       {"role": "user", "content": user}]})
        text = (r["choices"][0]["message"].get("content") or "").strip()
        if not text:
            raise RuntimeError("沒有文字輸出")
        return text, r.get("model", cfg["model"])
    return call


def _gemini(cfg):
    def call(system, user):
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent",
                  {"x-goog-api-key": cfg["api_key"]},
                  {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}]})
        parts = r["candidates"][0]["content"].get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise RuntimeError("沒有文字輸出")
        return text, cfg["model"]
    return call


def _claude_bin():
    return shutil.which("claude") or next((p for p in (os.path.expanduser("~/.local/bin/claude"),
                                                       "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
                                           if os.path.exists(p)), None)


def _cc_model(model):
    """Claude Code 用別名（opus／sonnet／haiku），新版模型名稱舊版 CLI 不一定認得"""
    low = (model or "").lower()
    return next((a for a in ("opus", "sonnet", "haiku") if a in low), "sonnet")


def _claude_code(cfg):
    """展示用：叫本機 Claude Code（claude -p）產生。不給工具、不載入設定與 MCP、不留 session，
    在空的暫存資料夾執行（不會讀到專案檔案）。拿掉 ANTHROPIC_API_KEY，用 Claude Code 自己登入的帳號。"""
    def call(system, user):
        exe = _claude_bin()
        if not exe:
            raise RuntimeError("這台電腦沒有 Claude Code（claude 指令）")
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([exe, "-p", "--model", _cc_model(cfg.get("model")), "--system-prompt", system,
                                "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                                "--no-session-persistence", "--output-format", "json"],
                               input=user, capture_output=True, text=True, timeout=CLAUDE_CODE_TIMEOUT,
                               cwd=cwd, env=env)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            raise RuntimeError(f"Claude Code 沒有回應（{(r.stderr or r.stdout).strip()[:200]}）")
        if out.get("is_error"):
            raise RuntimeError(f"Claude Code 錯誤：{str(out.get('result'))[:200]}")
        text = (out.get("result") or "").strip()
        if not text:
            raise RuntimeError("沒有文字輸出")
        mu = out.get("modelUsage") or {}          # Claude Code 內部也會用小模型；取輸出最多的那個
        used = max(mu, key=lambda k: (mu[k] or {}).get("outputTokens", 0)) if mu else None
        return text, used or _cc_model(cfg.get("model"))
    return call


def _ollama(cfg):
    def call(system, user):
        r = _post("http://127.0.0.1:11434/api/chat", {},
                  {"model": cfg["model"], "stream": False,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        text = (r.get("message", {}).get("content") or "").strip()
        if not text:
            raise RuntimeError("沒有文字輸出")
        return text, cfg["model"]
    return call


def make_llm(cfg):
    """依設定回傳 llm(system, user) -> (text, model)；沒設定回傳 None"""
    prov = cfg.get("provider")
    if prov not in PROVIDERS or not cfg.get("model"):
        return None
    check_model(cfg["model"])
    if PROVIDERS[prov]["needs_key"] and not cfg.get("api_key"):
        return None
    if prov == "anthropic" and is_demo_key(cfg.get("api_key")):
        return _claude_code(cfg)
    if prov == "anthropic":
        from daily_report import claude_llm
        return lambda system, user: claude_llm(system, user, api_key=cfg["api_key"], model=cfg["model"])
    return {"openai": _openai, "gemini": _gemini, "ollama": _ollama}[prov](cfg)


def describe(cfg):
    """「由誰整理」顯示用"""
    prov = cfg.get("provider")
    return PROVIDERS[prov]["label"] if prov in PROVIDERS else None


def main():
    import argparse
    ap = argparse.ArgumentParser(description="作息報告的 LLM 設定")
    ap.add_argument("--demo-key", action="store_true",
                    help="設成 Anthropic＋展示用金鑰（sk-ant-demo-…）：報告改由本機 Claude Code 產生，不需要真的 API 金鑰")
    args = ap.parse_args()
    if args.demo_key:
        cfg = save({"provider": "anthropic", "model": PROVIDERS["anthropic"]["default_model"],
                    "api_key": DEMO_PREFIX + secrets.token_hex(20)})
        print(f"✓ 已設定：Anthropic Claude（{cfg['model']}），展示用金鑰 …{cfg['api_key'][-4:]} → 由本機 Claude Code 產生報告"
              f"\n  設定檔：{os.path.relpath(PATH, ROOT)}（不進 git）")
    else:
        print(json.dumps(public(load()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
