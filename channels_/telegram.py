import secrets
import requests
from django.conf import settings
from jobs.worker import Retry

API = "https://api.telegram.org/bot{}/{}"


def api(token, method, **data):
    try:
        r = requests.post(API.format(token, method), json=data, timeout=20).json()
    except requests.RequestException:
        raise Retry(30)
    if not r.get("ok"):
        if r.get("error_code") == 429:
            raise Retry(int(r.get("parameters", {}).get("retry_after", 10)))
        raise ValueError(r.get("description", "خطای تلگرام"))
    return r["result"]


def connect(account, token):
    me = api(token, "getMe")
    account.external_id, account.username = str(me["id"]), me.get("username", "")
    account.set_token(token)
    account.full_clean()
    account.save()
    hook_secret = secrets.token_hex(24)
    from core.models import Setting
    Setting.put(f"tg_hook_{account.id}", hook_secret, secret=True)
    api(token, "setWebhook", url=f"{settings.PUBLIC_URL}/hooks/tg/{account.id}/",
        secret_token=hook_secret, allowed_updates=["message", "callback_query"])


def typing(account, chat_id):
    api(account.token(), "sendChatAction", chat_id=chat_id, action="typing")


def send(account, chat_id, text, buttons=None):
    extra = {}
    if buttons:
        extra["reply_markup"] = {"inline_keyboard": [[
            {"text": b["title"], **({"url": b["url"]} if b.get("url") else {"callback_data": (b.get("payload") or b["title"])[:64]})}
        ] for b in buttons]}
    return api(account.token(), "sendMessage", chat_id=chat_id, text=text, **extra)


def send_voice(account, chat_id, path):
    try:
        with open(path, "rb") as f:
            r = requests.post(API.format(account.token(), "sendVoice"), data={"chat_id": chat_id}, files={"voice": f}, timeout=60).json()
    except requests.RequestException:
        raise Retry(30)
    if not r.get("ok"):
        raise ValueError(r.get("description", "خطای تلگرام"))
    return r["result"]
