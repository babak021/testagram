"""Operator inbox: Instagram (direct / story / comment), WhatsApp, Telegram. Reads Contact/Inbound/Outbound; replies go through the normal Outbound queue."""
import datetime as dt
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Exists, Max, OuterRef, Q, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from automation import engine
from channels_ import whatsapp
from automation.models import Contact, Inbound, Outbound
from core.security import to_int
from .models import ReadMark, WaMsg

PLATFORMS = [("ig", "اینستاگرام"), ("wa", "واتس‌اپ"), ("tg", "تلگرام")]
GROUPS = {"dm": ("دایرکت", ("dm",)), "story": ("استوری", ("story_reply", "story_mention")), "comment": ("کامنت", ("comment", "live"))}
KIND_FA = {"dm": "پیام", "comment": "کامنت", "live": "کامنت لایو", "story_reply": "ریپلای استوری", "story_mention": "منشن استوری"}
OUT_FA = {"public_reply": "پاسخ زیر کامنت", "private_reply": "پیام خصوصی به کامنت", "voice": "پیام صوتی"}
TRIGGER_GROUP = {"story_reply": "story", "story_mention": "story", "comment": "comment", "live": "comment"}
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
MAX_LEN = 1000


def _groups(p):
    return list(GROUPS) if p == "ig" else ["dm"]


def _check(p, g):
    if p not in dict(PLATFORMS) or g not in _groups(p):
        raise Http404


def _out_group(o):
    if o.action in ("private_reply", "public_reply"):
        return "comment"
    tab = (o.extra or {}).get("tab")
    if tab in GROUPS:
        return tab
    rule = o.run.rule if o.run_id else None
    return TRIGGER_GROUP.get(rule.trigger, "dm") if rule else "dm"


def unread_counts():
    """{(platform, group): number of conversations with an inbound message newer than the operator's last visit}"""
    out = {}
    for p, _ in PLATFORMS:
        for g in _groups(p):
            if p == "wa":
                last = dict(WaMsg.objects.filter(mine=False, deleted=False).values_list("contact").annotate(m=Max("at")))
                marks = dict(ReadMark.objects.filter(tab=g, contact__account__kind=p).values_list("contact_id", "at"))
                out[(p, g)] = sum(1 for c, m in last.items() if m > marks.get(c, EPOCH))
                continue
            last = dict(Inbound.objects.filter(contact__account__kind=p, kind__in=GROUPS[g][1]).values_list("contact").annotate(m=Max("created")))
            marks = dict(ReadMark.objects.filter(tab=g, contact__account__kind=p).values_list("contact_id", "at"))
            out[(p, g)] = sum(1 for c, m in last.items() if m > marks.get(c, EPOCH))
    return out


def unread_total():
    """For the sidebar badge; cached briefly so every page does not pay for it."""
    return cache.get_or_set("inbox_unread", lambda: sum(unread_counts().values()), 15)


def _wa_rows(q="", only_unread=False):
    last = WaMsg.objects.filter(contact=OuterRef("pk"), deleted=False).order_by("-at")
    qs = (Contact.objects.filter(account__kind="wa").select_related("account")
          .annotate(last=Subquery(last.values("at")[:1]), txt=Subquery(last.values("text")[:1]), lk=Subquery(last.values("kind")[:1]), lm=Subquery(last.values("mine")[:1]),
                    inc=Subquery(WaMsg.objects.filter(contact=OuterRef("pk"), mine=False, deleted=False).order_by("-at").values("at")[:1]),
                    pend=Subquery(Outbound.objects.filter(contact=OuterRef("pk"), status__in=("pending", "held")).order_by().values("contact").annotate(n=Count("id")).values("n")))
          .filter(last__isnull=False))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(external_id__icontains=q) | Exists(WaMsg.objects.filter(contact=OuterRef("pk"), text__icontains=q)))
    rows = list(qs.order_by("-last")[:400])
    marks = dict(ReadMark.objects.filter(tab="dm", contact_id__in=[c.pk for c in rows]).values_list("contact_id", "at"))
    for c in rows:
        c.unread = bool(c.inc) and c.inc > marks.get(c.pk, EPOCH)
        c.txt = ("شما: " if c.lm else "") + (c.txt or MEDIA_FA.get(c.lk, ""))
        c.kind_fa = ""
    if only_unread:
        rows = [c for c in rows if c.unread]
    return rows[:150]


MEDIA_FA = {"image": "عکس", "video": "ویدیو", "voice": "پیام صوتی", "audio": "فایل صوتی", "sticker": "استیکر", "doc": "سند", "contact": "مخاطب", "location": "موقعیت مکانی"}
VIA_FA = {"bot": "ربات", "manual": "دستی", "phone": "از گوشی"}


def _wa_thread(c):
    items = []
    for m in c.wamsgs.all():
        text = "این پیام حذف شد" if m.deleted else (m.text or (f"«{MEDIA_FA[m.kind]}»" if m.kind in MEDIA_FA else ""))
        items.append({"d": "out" if m.mine else "in", "t": m.at, "text": text, "label": VIA_FA.get(m.via, "") if m.mine else "", "cid": "", "st": "sent" if m.mine else "",
                      "tick": m.status if m.mine else 0, "edited": m.edited and not m.deleted, "gone": m.deleted})
    for o in c.outbound.exclude(status__in=("cancelled", "sent")):  # sent ones already arrive from WhatsApp itself
        items.append({"d": "out", "t": o.sent_at or o.due_at, "text": o.text or ("پیام صوتی" if o.action == "voice" else ""), "cid": "",
                      "label": "دستی" if o.manual else "ربات", "st": o.status, "err": o.error if o.status == "failed" else ""})
    items.sort(key=lambda x: x["t"])
    prev = None
    for it in items:
        day = timezone.localtime(it["t"]).date()
        it["new_day"] = day != prev
        prev = day
    return items


def _rows(p, g, q="", only_unread=False):
    if p == "wa":
        return _wa_rows(q, only_unread)
    kinds = GROUPS[g][1]
    last_in = Inbound.objects.filter(contact=OuterRef("pk"), kind__in=kinds).order_by("-created")
    pend = Outbound.objects.filter(contact=OuterRef("pk"), status__in=("pending", "held")).order_by().values("contact").annotate(n=Count("id")).values("n")
    qs = (Contact.objects.filter(account__kind=p).select_related("account")
          .annotate(last=Subquery(last_in.values("created")[:1]), txt=Subquery(last_in.values("text")[:1]), lk=Subquery(last_in.values("kind")[:1]), pend=Subquery(pend))
          .filter(last__isnull=False))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(username__icontains=q) | Q(phone__icontains=q) | Q(external_id__icontains=q)
                       | Exists(Inbound.objects.filter(contact=OuterRef("pk"), kind__in=kinds, text__icontains=q)))
    rows = list(qs.order_by("-last")[:400])
    marks = dict(ReadMark.objects.filter(tab=g, contact_id__in=[c.pk for c in rows]).values_list("contact_id", "at"))
    for c in rows:
        c.unread = c.last > marks.get(c.pk, EPOCH)
        c.kind_fa = KIND_FA.get(c.lk, "")
    if only_unread:
        rows = [c for c in rows if c.unread]
    return rows[:150]


def _thread(c, g):
    if c.account.kind == "wa":
        return _wa_thread(c)
    items = [{"d": "in", "t": i.created, "text": i.text, "label": KIND_FA.get(i.kind, i.kind), "cid": i.comment_id if i.kind in ("comment", "live") else "", "st": ""}
             for i in c.inbound.filter(kind__in=GROUPS[g][1])]
    for o in c.outbound.exclude(status="cancelled").select_related("run__rule"):
        if c.account.kind == "ig" and _out_group(o) != g:
            continue
        items.append({"d": "out", "t": o.sent_at or o.due_at, "text": o.text or ("پیام صوتی" if o.action == "voice" else ""), "cid": "",
                      "label": OUT_FA.get(o.action) or ("دستی" if o.manual else "خودکار"), "st": o.status, "err": o.error if o.status == "failed" else ""})
    items.sort(key=lambda x: x["t"])
    prev = None
    for it in items:
        day = timezone.localtime(it["t"]).date()
        it["new_day"] = day != prev
        prev = day
    return items


def _mark_read(c, g):
    ReadMark.objects.update_or_create(contact=c, tab=g, defaults={"at": timezone.now()})
    cache.delete_many(["inbox_unread", "inbox_unread_map"])


def _handle_post(request, c, p, g):
    act = request.POST.get("act")
    if act == "toggle_human":
        c.human = not c.human
        c.save(update_fields=["human"])
        if c.human:
            c.outbound.filter(status__in=["pending", "held"], manual=False).update(status="cancelled")
        return
    if act != "reply":
        return
    text = request.POST.get("text", "").strip()
    if not text:
        return messages.error(request, "متن پاسخ خالی است")
    if len(text) > MAX_LEN:
        return messages.error(request, f"پاسخ حداکثر {MAX_LEN} حرف می‌تواند باشد")
    action, cid = "dm", ""
    if p == "ig" and g == "comment":
        cid = request.POST.get("comment_id", "").strip()[:64]
        if not cid:
            last = c.inbound.filter(kind__in=GROUPS["comment"][1]).exclude(comment_id="").order_by("-created").first()
            cid = last.comment_id if last else ""
        if not cid or not c.inbound.filter(comment_id=cid).exists():
            return messages.error(request, "کامنتی برای پاسخ پیدا نشد")
        action = "private_reply" if request.POST.get("mode") == "private" else "public_reply"
    Outbound.objects.create(contact=c, action=action, text=text, comment_id=cid, extra={"tab": g}, manual=True, due_at=timezone.now())
    c.outbound.filter(status__in=["pending", "held"], manual=False).update(status="cancelled")


CHAN = {"wa": "/whatsapp/chat/", "tg": "/telegram/chat/"}   # WhatsApp/Telegram chats live in their own sections; the inbox is Instagram only


def _urls(p, g, wa_page):
    if wa_page:
        b = CHAN[p]
        return {"chat": b, "list": b + "list/", "tab": b}
    return {"chat": f"/inbox/{p}/{g}/", "list": f"/inbox/{p}/{g}/list/", "tab": f"/inbox/{p}/{g}/"}


def _wa_down():
    st = cache.get("conn_wa")
    if st is None:
        try:
            st = (whatsapp.status() or {}).get("status") == "open"
        except Exception:  # noqa: BLE001
            st = False
        cache.set("conn_wa", st, 10)
    return not st


def _chan(p, g, wa_page):
    """wa_page=True is the WhatsApp/Telegram section (p is 'wa' or 'tg'); the inbox URLs accept Instagram only."""
    if wa_page:
        return (wa_page if wa_page in CHAN else "wa"), "dm"
    if p != "ig":
        raise Http404
    return p, g


@login_required
def unread_json(request):
    """Header/sidebar badges, polled every few seconds: unread conversations per platform and per Instagram tab."""
    from django.http import JsonResponse
    c = cache.get("inbox_unread_map")
    if c is None:
        c = {f"{a}_{b}": n for (a, b), n in unread_counts().items()}
        cache.set("inbox_unread_map", c, 3)
    tot = {k: sum(n for x, n in c.items() if x.startswith(k + "_")) for k, _ in PLATFORMS}
    return JsonResponse({"p": tot, "g": c}, headers={"Cache-Control": "no-store"})


@login_required
def page(request, p="ig", g="dm", pk=None, wa_page=False):
    p, g = _chan(p, g, wa_page)
    _check(p, g)
    c = get_object_or_404(Contact.objects.select_related("account"), pk=pk, account__kind=p) if pk else None
    if c and request.method == "POST":
        _handle_post(request, c, p, g)
        return redirect(request.get_full_path())
    if c:
        _mark_read(c, g)
    q, only = request.GET.get("q", "").strip()[:60], request.GET.get("unread") == "1"
    counts = unread_counts()
    ctx = {"p": p, "g": g, "c": c, "q": q, "only": only, "rows": _rows(p, g, q, only), "platforms": PLATFORMS, "groups": [(k, GROUPS[k][0]) for k in _groups(p)],
           "counts": {f"{a}_{b}": n for (a, b), n in counts.items()}, "p_total": {a: sum(n for (x, _), n in counts.items() if x == a) for a, _ in PLATFORMS},
           "qs": request.GET.urlencode(), "u": _urls(p, g, wa_page), "wa_page": wa_page}
    if wa_page:
        ctx.update(tab="chats", wa_down=_wa_down() if p == "wa" else False)
    if c:
        ctx.update(thread=_thread(c, g), last_comment=(c.inbound.filter(kind__in=GROUPS["comment"][1]).exclude(comment_id="").order_by("-created").first() if g == "comment" else None))
        if p == "ig" and g != "comment":
            left = (c.last_inbound + dt.timedelta(hours=24) - timezone.now()) if c.last_inbound else dt.timedelta(0)
            ctx["window_open"] = engine.window_open(c)
            ctx["window_h"] = max(0, int(left.total_seconds() // 3600))
    return render(request, "inbox.html", ctx)


@login_required
def rows_part(request, p="wa", g="dm", wa_page=False):
    p, g = _chan(p, g, wa_page)
    _check(p, g)
    sel = to_int(request.GET.get("sel"))
    return render(request, "_ix_list.html", {"p": p, "g": g, "rows": _rows(p, g, request.GET.get("q", "").strip()[:60], request.GET.get("unread") == "1"), "sel": sel,
                                              "qs": request.GET.urlencode(), "u": _urls(p, g, wa_page)})


@login_required
def messages_part(request, p="wa", g="dm", pk=None, wa_page=False):
    p, g = _chan(p, g, wa_page)
    _check(p, g)
    c = get_object_or_404(Contact.objects.select_related("account"), pk=pk, account__kind=p)
    _mark_read(c, g)
    return render(request, "_ix_msgs.html", {"c": c, "p": p, "g": g, "thread": _thread(c, g)})
