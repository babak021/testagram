"""Client for the internal Baileys sidecar (unofficial WhatsApp Web; user accepted ban risk)."""
import os
import requests
from jobs.worker import Retry

BASE = os.environ.get("WA_URL", "http://wa:3000")


def _h():
    return {"X-WA-Secret": os.environ.get("WA_SECRET", "")}


def _req(method, path, **kw):
    try:
        r = requests.request(method, BASE + path, headers=_h(), timeout=20, **kw)
    except requests.RequestException:
        raise Retry(30)
    if r.status_code >= 500:
        raise Retry(30)
    r.raise_for_status()
    return r.json() if r.content else {}


def status():
    try:
        return _req("GET", "/status")
    except Exception:
        return {"status": "offline"}


def qr():
    return _req("GET", "/qr").get("dataUrl")


def read(jid, msg_id):
    return _req("POST", "/read", json={"jid": jid, "id": msg_id})


def typing(jid, ms):
    return _req("POST", "/typing", json={"jid": jid, "ms": int(ms)})


def send(jid, text):
    return _req("POST", "/send", json={"jid": jid, "text": text})


def logout():
    return _req("POST", "/logout")


def reconnect():
    return _req("POST", "/reconnect")


def send_voice(jid, path):
    import base64
    with open(path, "rb") as f:
        return _req("POST", "/send-voice", json={"jid": jid, "b64": base64.b64encode(f.read()).decode()})
