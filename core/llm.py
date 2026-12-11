"""The server's own model (one OpenAI-compatible gateway, e.g. the 9router combo on the host). Every AI feature goes through here.
Settings: llm_url / llm_model / llm_key[encrypted]; written by `manage.py configure --llm-url --llm-model` (key from env DIRECT_LLM_KEY)."""
import json
import requests
from core.models import Setting


class NotReady(Exception):
    pass


def cfg(prefix=""):
    """(url, model, key). A feature-specific prefix (studio_ai_, ins_ai_) wins when set; otherwise the shared llm_ setting."""
    for p in ([prefix] if prefix else []) + ["llm_"]:
        url, model = Setting.get(f"{p}url") or "", Setting.get(f"{p}model") or ""
        if url and model:
            return url.rstrip("/"), model, Setting.get(f"{p}key") or ""
    return None


def ready(prefix=""):
    return cfg(prefix) is not None


def headers(key):
    return {"Authorization": f"Bearer {key}"} if key else {}


def chat(system, user, max_tokens=1200, timeout=90, prefix="", history=None):
    c = cfg(prefix)
    if not c:
        raise NotReady("مدل هوش مصنوعی سرور تنظیم نشده است")
    msgs = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": user}]
    r = requests.post(f"{c[0]}/chat/completions", headers=headers(c[2]), timeout=timeout,
                      json={"model": c[1], "max_tokens": max_tokens, "stream": False, "messages": msgs})
    r.raise_for_status()
    raw = r.text
    if raw.lstrip().startswith("data:"):  # some gateways stream even when asked not to
        out = []
        for ln in raw.splitlines():
            if ln.startswith("data:") and "[DONE]" not in ln:
                try:
                    out.append(json.loads(ln[5:])["choices"][0].get("delta", {}).get("content") or "")
                except (ValueError, KeyError, IndexError):
                    pass
        text = "".join(out)
    else:
        text = r.json()["choices"][0]["message"]["content"] or ""
    return text.strip()
