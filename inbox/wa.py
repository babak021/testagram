"""WhatsApp mirror: the sidecar posts every 1:1 message (history, live, typed on the phone), receipts, edits and deletions in batches."""
import datetime as dt
from datetime import timedelta
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from automation.models import Contact, Outbound
from channels_ import whatsapp
from channels_.models import Account
from jobs.worker import Retry, handler
from .models import ReadMark, WaMsg


def _account():
    acc = Account.objects.filter(kind="wa").order_by("-active", "id").first()
    if acc:
        return acc
    me = (whatsapp.status() or {}).get("me")
    if not me:
        return None
    return Account.objects.get_or_create(kind="wa", external_id=me, defaults={"username": me.split("@")[0].split(":")[0]})[0]


def _at(ts):
    try:
        return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc) if ts else timezone.now()
    except (TypeError, ValueError, OverflowError, OSError):
        return timezone.now()


def _contact(acc, jid, name=""):
    c, _ = Contact.objects.get_or_create(account=acc, external_id=jid)
    ch = []
    if name and not c.name:
        c.name = name[:120]; ch.append("name")
    if not c.phone and jid.endswith("@s.whatsapp.net"):
        c.phone = "+" + jid.split("@")[0]; ch.append("phone")
    if ch:
        c.save(update_fields=ch)
    return c


def _msg(acc, it, now):
    jid, wid = (it.get("jid") or "")[:64], (it.get("id") or "")[:64]
    if not jid or not wid:
        return False
    c = _contact(acc, jid, it.get("name") or "")
    mine, via = bool(it.get("mine")), ""
    if mine:
        o = Outbound.objects.filter(extra__wa_id=wid).first()
        busy = Outbound.objects.filter(contact=c, status__in=("pending", "sent"), due_at__gte=now - timedelta(seconds=90), due_at__lte=now + timedelta(seconds=5)).exists()
        via = ("manual" if o.manual else "bot") if o else ("bot" if busy else "phone")
    try:
        with transaction.atomic():
            WaMsg.objects.create(contact=c, wa_id=wid, mine=mine, kind=(it.get("kind") or "text")[:8], text=(it.get("text") or "")[:4000],
                                 at=_at(it.get("ts")), status=max(0, min(3, int(it.get("status") or 0))), via=via)
    except IntegrityError:
        return False
    if it.get("h"):  # imported history is not "unread"
        ReadMark.objects.get_or_create(contact=c, tab="dm", defaults={"at": now})
    elif via == "phone":  # the owner answered from the phone: the bot must not talk over them
        c.outbound.filter(status__in=("pending", "held"), manual=False).update(status="cancelled")
    return True


@handler("wamirror")
def mirror(p):
    items = [i for i in (p.get("items") or []) if isinstance(i, dict)]
    acc = _account()
    if not acc:
        raise Retry(30)
    now, live = timezone.now(), []
    for it in items:
        t = it.get("t")
        if t == "msg":
            if _msg(acc, it, now) and it.get("bot") and it.get("text"):
                live.append(it)
        elif t == "st":
            WaMsg.objects.filter(wa_id=str(it.get("id") or ""), status__lt=int(it.get("status") or 0)).update(status=int(it["status"]))
        elif t == "edit":
            WaMsg.objects.filter(wa_id=str(it.get("id") or "")).update(text=(it.get("text") or "")[:4000], edited=True)
        elif t == "del":
            WaMsg.objects.filter(wa_id=str(it.get("id") or "")).update(deleted=True)
        elif t == "read":
            c = Contact.objects.filter(account=acc, external_id=str(it.get("jid") or "")).first()
            if c:
                ReadMark.objects.update_or_create(contact=c, tab="dm", defaults={"at": now})
        elif t == "contacts":
            for x in it.get("list") or []:
                if isinstance(x, dict) and x.get("name"):
                    Contact.objects.filter(account=acc, external_id=str(x.get("jid") or ""), name="").update(name=str(x["name"])[:120])
    cache.delete("inbox_unread")
    from automation.handlers import on_event
    for it in live:  # only live, incoming, text: same bot path as before
        on_event({"src": "wa", "ev": {"id": it["id"], "jid": it["jid"], "name": it.get("name") or "", "text": it["text"]}})
