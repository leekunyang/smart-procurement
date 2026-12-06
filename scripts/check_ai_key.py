"""Check that the AI settings in .env work: one tiny request, prints only the outcome.

Usage (from the project folder):
    Windows:  .venv\\Scripts\\python.exe scripts\\check_ai_key.py
    Mac:      .venv/bin/python scripts/check_ai_key.py

The key itself is never printed, and error bodies are not shown (they can echo request details).
"""
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
LABELS = {400: "請求格式或模型名稱錯誤 / bad request or model name",
          401: "Token／金鑰無效 / invalid token or key",
          403: "權限不足或帳號 ID 不符 / no permission or wrong account ID",
          404: "帳號或模型不存在 / account or model not found",
          410: "模型已下架，請更新模型名稱 / model retired",
          429: "今日額度用完或速率限制 / daily quota or rate limit"}


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if not (ROOT / ".env").exists():
        sys.exit("找不到 .env：請先把 .env.example 複製成 .env 再填入。")
    load_dotenv(ROOT / ".env", override=True)
    provider = os.getenv("AI_PROVIDER", "openai").strip().lower()
    if provider == "cloudflare":
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        key = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
        model = os.getenv("CLOUDFLARE_MODEL", "").strip()
        if not re.fullmatch(r"[a-fA-F0-9]{32}", account):
            sys.exit("CLOUDFLARE_ACCOUNT_ID 格式不對：應為 32 個 0-9／a-f 字元。")
    elif provider == "openai":
        key = os.getenv("OPENAI_API_KEY", "").strip()
        model = os.getenv("OPENAI_MODEL", "").strip()
    else:
        sys.exit("AI_PROVIDER 只能是 cloudflare 或 openai。")
    if not key or not model:
        sys.exit("金鑰或模型名稱是空的，請檢查 .env。")
    print(f"供應商：{provider}　模型：{model}　金鑰：已設定（{len(key)} 字元，不顯示內容）")

    from openai import OpenAI, APIError
    try:
        if provider == "cloudflare":
            base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1"
            with OpenAI(api_key=key, base_url=base, timeout=60, max_retries=0) as client:
                reply = client.chat.completions.create(model=model, max_tokens=5, messages=[
                    {"role": "user", "content": "Reply with the single word OK."}])
            text = reply.choices[0].message.content if reply.choices else ""
        else:
            with OpenAI(api_key=key, timeout=60, max_retries=0) as client:
                reply = client.responses.create(model=model, input="Reply with the single word OK.",
                                                max_output_tokens=16, store=False)
            text = reply.output_text
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        sys.exit(f"失敗（HTTP {status}）：{LABELS.get(status, '連線、逾時或服務錯誤 / connection or service error')}")
    print(f"成功：模型回覆「{(text or '').strip()[:20]}」。")
    mode = os.getenv("PROCUREMENT_MODE", "offline_demo")
    if mode != "live_llm":
        print(f"注意：PROCUREMENT_MODE={mode}，網站目前不會呼叫模型；要用模型請改成 live_llm。")


if __name__ == "__main__":
    main()
