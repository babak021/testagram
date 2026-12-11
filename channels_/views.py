import hashlib
import hmac
import json
import os
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from core.models import Setting
from jobs.models import enqueue
from automation.models import SeenEvent


def _json(req):
    try:
        ev = json.loads(req.body)
    except ValueError:
        return None
    return ev if isinstance(ev, dict) else None


def _once(event_id):
    try:
        with transaction.atomic():
            SeenEvent.objects.create(id=event_id[:160])
        return True
    except IntegrityError:
        return False


@csrf_exempt
@require_POST
def zernio_hook(req):
    from django.conf import settings
    secret = settings.ZERNIO_WEBHOOK_SECRET or Setting.get("zernio_webhook_secret", "")
    mac = hmac.new(secret.encode(), req.body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(mac, req.headers.get("X-Zernio-Signature", "")):
        return HttpResponseBadRequest("bad signature")
    ev = _json(req)
    if ev is None:
        return HttpResponseBadRequest("bad body")
    if not _once(f"z:{ev.get('id') or hashlib.sha256(req.body).hexdigest()}"):  # id-less event: dedupe by body, never by None
        return HttpResponse("dup")
    enqueue("event", {"src": "zernio", "ev": ev})
    return HttpResponse("ok")


@csrf_exempt
@require_POST
def wa_hook(req):
    if not hmac.compare_digest(os.environ.get("WA_SECRET", "x"), req.headers.get("X-WA-Secret", "")):
        return HttpResponseForbidden()
    ev = _json(req)
    if ev is None:
        return HttpResponseBadRequest("bad body")
    if ev.get("t") == "batch":  # mirror batch (dedupe is per WhatsApp message id, in the handler)
        if isinstance(ev.get("items"), list):
            enqueue("wamirror", {"items": ev["items"][:200]})
        return HttpResponse("ok")
    if not _once(f"wa:{ev.get('id')}"):
        return HttpResponse("dup")
    enqueue("event", {"src": "wa", "ev": ev})
    return HttpResponse("ok")


@csrf_exempt
@require_POST
def tg_hook(req, account_id):
    secret = Setting.get(f"tg_hook_{account_id}", "")
    if not secret or not hmac.compare_digest(secret, req.headers.get("X-Telegram-Bot-Api-Secret-Token", "")):
        return HttpResponseForbidden()
    ev = _json(req)
    if ev is None:
        return HttpResponseBadRequest("bad body")
    if not _once(f"tg:{account_id}:{ev.get('update_id')}"):
        return HttpResponse("dup")
    enqueue("event", {"src": "tg", "account": account_id, "ev": ev})
    return HttpResponse("ok")
