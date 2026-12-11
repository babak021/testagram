"""One function: ask the configured AI provider for a short reply. Config lives in Setting (key encrypted)."""
import requests
from core.models import Setting

PROVIDERS = {"openai": "GPT (OpenAI)", "anthropic": "Claude (Anthropic)", "xai": "Grok (xAI)", "gemini": "Gemini (Google)"}
DEFAULT_PROMPT = "تو پشتیبان فروش یک کسب‌وکار هستی. کوتاه، مؤدب و به زبان کاربر جواب بده. اگر جواب را نمی‌دانی، بگو همکار انسانی بعداً پاسخ می‌دهد."


def reply(kind, text):
    g = lambda k: Setting.get(f"ai_{kind}_{k}") or ""
    prov, key, model, system = g("provider"), g("key"), g("model"), g("prompt") or DEFAULT_PROMPT
    if prov not in PROVIDERS or not key or not model:
        raise ValueError("AI not configured")
    if prov in ("openai", "xai"):
        url = "https://api.openai.com/v1/chat/completions" if prov == "openai" else "https://api.x.ai/v1/chat/completions"
        r = requests.post(url, headers={"Authorization": f"Bearer {key}"}, timeout=40,
                          json={"model": model, "max_tokens": 400, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    if prov == "anthropic":
        r = requests.post("https://api.anthropic.com/v1/messages", headers={"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=40,
                          json={"model": model, "max_tokens": 400, "system": system, "messages": [{"role": "user", "content": text}]})
        r.raise_for_status()
        return r.json()["content"][0]["text"].strip()
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", headers={"x-goog-api-key": key}, timeout=40,
                      json={"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": text}]}]})
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
