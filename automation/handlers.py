"""Job handlers: event (normalise) -> think (decide, debounced) -> pace (send humanly)."""
import os
import random
from datetime import timedelta
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from channels_ import telegram, whatsapp, zernio
from channels_.models import Account
from core.models import Behavior, Setting
from jobs.models import Job, enqueue
from jobs.worker import Retry, handler
from . import ai, engine, flow as flowmod, gate, humanize
from .models import Contact, Inbound, Outbound, Rule, Run

ZERNIO_DAILY_MAX = 330  # 10,000 outbound DMs per month / 30 days (docs.zernio.com/pricing/inbox)

STOP_WORDS = {"لغو", "stop", "استاپ"}


# ---------- normalise -------------------------------------------------------
def _zernio(ev):
    """Return list of dicts {account, sender, name, username, conv, kind, text, comment_id, media_id, ext}.
    Accepts v2 (type/data.object) and v1 (event/message) payload shapes."""
    typ = ev.get("type") or ev.get("event") or ""
    data = ev.get("data") or {}
    obj = data.get("object") or ev.get("message") or ev.get("comment") or {}
    acc_id = ((ev.get("account") or {}).get("accountId") or data.get("accountId") or obj.get("accountId")
              or (data.get("account") or {}).get("accountId"))
    if typ.startswith("account."):
        a = ev.get("account") or data.get("object") or {}
        Account.objects.filter(external_id=a.get("accountId") or a.get("id") or "").update(
            active=typ == "account.connected")
        return []
    if typ.startswith("post."):
        from publishing import service
        po = obj or ev.get("post") or data.get("post") or {}
        service.on_event(typ, po.get("id") or data.get("postId") or "", po)
        return []
    acc = Account.objects.filter(external_id=acc_id, active=True).first() if acc_id else None
    if not acc:
        return []
    if typ == "message.received":
        if obj.get("direction", "incoming") != "incoming":
            return []
        sender = obj.get("senderId") or (obj.get("sender") or {}).get("id")
        kind = "story_mention" if obj.get("isStoryMention") else "story_reply" if obj.get("storyReply") else "dm"
        return [dict(account=acc, sender=sender, name=obj.get("senderName") or (obj.get("sender") or {}).get("name", ""),
                     username=(obj.get("sender") or {}).get("username", ""),
                     conv=obj.get("conversationId") or (ev.get("conversation") or {}).get("id", ""),
                     kind=kind, text=obj.get("message") or obj.get("text") or "", comment_id="", media_id="",
                     ext=f"zm:{obj.get('id')}")]
    if typ == "comment.received":
        frm = obj.get("from") or obj.get("author") or {}
        if frm.get("isOwner"):
            return []
        return [dict(account=acc, sender=frm.get("id"), name=frm.get("name") or "", username=frm.get("username") or "",
                     conv="", kind="live" if data.get("isLive") else "comment", text=obj.get("message") or obj.get("text") or "",
                     comment_id=obj.get("id") or "", media_id=(data.get("post") or {}).get("platformPostId", ""),
                     ext=f"zc:{obj.get('id')}")]
    if typ in ("message.sent", "message.failed"):
        return []
    return []


def _wa(ev):
    acc = Account.objects.filter(kind="wa", active=True).first()
    if not acc or not ev.get("jid"):
        return []
    return [dict(account=acc, sender=ev["jid"], name=ev.get("name") or "", username="", conv=ev["jid"], kind="dm",
                 text=ev.get("text") or "", comment_id="", media_id="", ext=f"wa:{ev.get('id')}", wa_msg_id=ev.get("id"))]


def _tg(account_id, ev):
    acc = Account.objects.filter(pk=account_id, kind="tg", active=True).first()
    m = ev.get("message") or {}
    text = m.get("text") or ""
    if ev.get("callback_query"):
        cq = ev["callback_query"]
        m, text = cq.get("message") or {}, cq.get("data") or ""
        m = {**m, "from": cq.get("from") or {}}
    if not acc or not m.get("chat") or (m.get("chat") or {}).get("type") != "private":
        return []
    u = m.get("from") or {}
    return [dict(account=acc, sender=str(m["chat"]["id"]), name=" ".join(filter(None, [u.get("first_name"), u.get("last_name")])),
                 username=u.get("username") or "", conv=str(m["chat"]["id"]), kind="dm", text=text,
                 comment_id="", media_id="", ext=f"tg:{acc.id}:{ev.get('update_id')}")]


@handler("event")
def on_event(p):
    src, ev = p["src"], p["ev"]
    items = _zernio(ev) if src == "zernio" else _wa(ev) if src == "wa" else _tg(p.get("account"), ev)
    now = timezone.now()
    for it in items:
        if not it["sender"]:
            continue
        c, _ = Contact.objects.get_or_create(account=it["account"], external_id=str(it["sender"]))
        c.name = c.name or it["name"]
        c.username = c.username or it["username"]
        if it["conv"]:
            c.conversation_id = it["conv"]
        if it["account"].kind == "wa" and not c.phone:
            c.phone = "+" + str(it["sender"]).split("@")[0]
        if it["kind"] != "comment":
            c.last_inbound = now
        c.save()
        try:
            with transaction.atomic():
                Inbound.objects.create(contact=c, kind=it["kind"], text=it["text"], comment_id=it["comment_id"],
                                       media_id=it["media_id"], external_id=it["ext"][:160], wa_msg_id=it.get("wa_msg_id") or "")
        except IntegrityError:
            continue
        b = Behavior.load()
        due = now + timedelta(seconds=b.debounce_s)
        pend = Job.objects.filter(kind="think", status="queued", payload__contact=c.id).first()
        if pend:  # user still typing: push the decision back
            pend.run_at = due
            pend.save(update_fields=["run_at"])
        else:
            enqueue("think", {"contact": c.id}, run_at=due)


# ---------- decide ----------------------------------------------------------
def _deadline(c, kind):
    if c.account.kind != "ig":
        return None
    if kind in ("comment", "live"):
        return timezone.now() + timedelta(days=7) - timedelta(hours=1)
    return c.last_inbound + timedelta(hours=24) - timedelta(minutes=10) if c.last_inbound else None


def _repeat_blocked(rule, c):
    """Always once per person; a repeat is answered by a single short reminder (see _remind)."""
    return Run.objects.filter(rule=rule, contact=c, status__in=["queued", "sent"]).exists()


def _remind(rule, c, b, kind, comment_id):
    """One reminder per person per campaign, never more (no spam loop)."""
    if c.state.get(f"reminded_{rule.id}"):
        return
    c.state[f"reminded_{rule.id}"] = True
    c.save(update_fields=["state"])
    text = engine.reminder_for(rule, c)
    if kind in ("comment", "live") and c.account.kind == "ig":
        items = [{"action": "private_reply", "text": text, "comment_id": comment_id}]
    else:
        items = [{"action": "dm", "text": text}]
    _queue(c, items, b, kind, rule.instant)


def _queue(c, items, b, kind, instant, run=None):
    rows = humanize.plan(items, c, b, timezone.now(), _deadline(c, kind), instant=instant,
                         comment=kind in ("comment", "live"))
    for r in rows:
        r.run = run
    Outbound.objects.bulk_create(rows)


def _handoff(c, text):
    """Stop the bot for this contact and tell the operator (bell + unread badge show it)."""
    from core.models import Notice
    if c.human:
        return
    c.human = True
    c.save(update_fields=["human"])
    c.outbound.filter(status__in=["pending", "held"], manual=False).update(status="cancelled")
    label = {"wa": "واتس‌اپ", "tg": "تلگرام"}.get(c.account.kind, "")
    Notice.objects.create(kind="info", title=f"{label}: {(c.name or c.username or c.external_id)[:40]} منتظر پاسخ شماست"[:120], body=(text or "")[:300])


@handler("think")
def think(p):
    c = Contact.objects.select_related("account").get(pk=p["contact"])
    with transaction.atomic():
        new = list(Inbound.objects.select_for_update().filter(contact=c, processed=False).order_by("created"))
        Inbound.objects.filter(pk__in=[i.pk for i in new]).update(processed=True)
    if not new:
        return
    b = Behavior.load()
    last = engine.norm(new[-1].text)
    if last in STOP_WORDS:
        c.opted_out = True
        c.save(update_fields=["opted_out"])
        _queue(c, [{"action": "dm", "text": "لغو شد. دیگر پیام خودکار دریافت نمی‌کنید."}], b, "dm", True)
        return
    if c.human or c.opted_out:
        return
    Rule.wake()
    rules = list(Rule.objects.filter(account=c.account, active=True))
    first_ever = not Inbound.objects.filter(contact=c, created__lt=new[0].created).exists()
    # comments: one decision per comment; DMs: merged into one
    comments = [i for i in new if i.kind in ("comment", "live")]
    dms = [i for i in new if i.kind not in ("comment", "live")]
    jobs = [(i.kind, i.text, i.media_id, i.comment_id, i.external_id) for i in comments]
    if dms:
        kind = dms[-1].kind if dms[-1].kind in ("story_reply", "story_mention") else ("welcome" if first_ever else "dm")
        jobs.append((kind, " ".join(i.text for i in dms), "", "", dms[-1].external_id))
    if c.account.kind == "wa" and dms and dms[-1].wa_msg_id:
        c.state["last_wa_msg"] = dms[-1].wa_msg_id
        c.save(update_fields=["state"])
    for kind, text, media_id, comment_id, ev_id in jobs:
        grule = next((r for r in rules if r.id == c.state.get("gate_rule")), None) if c.state.get("gate_rule") else None
        if grule and kind not in ("comment", "live"):
            if gate.is_tap(text, grule.follow_gate):
                _gate_tap(c, grule, b, ev_id)
                continue
            if c.state.get("gate_btns"):  # they answered the plain-text opener: now buttons are allowed
                btns = c.state.pop("gate_btns")
                c.save(update_fields=["state"])
                _queue(c, [{"action": "dm", "text": engine.render(gate.pick((grule.follow_gate or {}).get("ask"), gate.DEFAULT_ASK), c),
                            "extra": {"buttons": btns}}], b, "dm", False)
                continue
        stepped = None
        if kind not in ("comment", "live"):
            fr = next((r for r in rules if r.id == c.state.get("flow_rule")), None)
            stepped = flowmod.step(fr, c.state, text) if fr else None
        if stepped:
            c.state["flow_btns"] = [b["title"] for b in stepped["buttons"]]
            c.save(update_fields=["state"])
            _queue(c, [{"action": "dm", "text": engine.render(stepped["text"], c), "extra": {"buttons": stepped["buttons"]} if stepped["buttons"] else {}}],
                   b, kind, False)
            continue
        rule = engine.pick(rules, kind, text, media_id)
        if kind in ("dm", "welcome") and c.account.kind in ("tg", "wa") and Setting.get(f"mode_{c.account.kind}") != "ai":
            # template mode: a template is sent ONCE per person; any later message (or one no template covers) goes to a human
            if not rule or Run.objects.filter(contact=c, rule__account=c.account).exists():
                _handoff(c, text)
                continue
        if not rule and kind in ("dm", "welcome") and c.account.kind in ("tg", "wa") and Setting.get(f"mode_{c.account.kind}") == "ai":
            try:
                ans = ai.reply(c.account.kind, text, c)
            except Exception as e:  # provider down or key wrong: stay silent, never loop
                import logging
                logging.getLogger(__name__).warning("ai reply failed: %s", e)
                continue
            if ans:
                _queue(c, [{"action": "dm", "text": ans}], b, "dm", False)
            continue
        if not rule:
            continue
        if _repeat_blocked(rule, c):
            _remind(rule, c, b, kind, comment_id)
            continue
        try:
            with transaction.atomic():
                run = Run.objects.create(rule=rule, contact=c, event_id=ev_id)
        except IntegrityError:
            continue
        if rule.require_follow and c.account.kind == "ig":
            if _gate_first(c, rule, b, kind, comment_id, run):
                continue
        msg = engine.render(engine.variant(rule.messages), c)
        items = []
        if kind in ("comment", "live") and c.account.kind == "ig":
            if msg:  # private reply must be plain text (non-follower rule)
                tail = "\nبرای دریافت لینک‌ها یک پیام بده" if rule.buttons else ""
                items.append({"action": "private_reply", "text": msg + tail, "comment_id": comment_id})
                if rule.buttons:
                    c.state.update(flow_rule=rule.id, flow_btns=[b["title"] for b in rule.buttons])
                    c.save(update_fields=["state"])
            pub = engine.variant(rule.public_replies)
            if pub:
                items.append({"action": "public_reply", "text": engine.render(pub, c), "comment_id": comment_id})
        else:
            parts = [x.strip() for x in msg.split("\n---\n") if x.strip()]
            for i, part in enumerate(parts):
                extra = {}
                if i == len(parts) - 1:
                    if rule.buttons:
                        extra["buttons"] = rule.buttons
                    if rule.attachment_url:
                        extra["attachment"] = rule.attachment_url
                items.append({"action": "dm", "text": part, "extra": extra})
            if rule.buttons and rule.flow:
                c.state.update(flow_rule=rule.id, flow_btns=[b["title"] for b in rule.buttons])
                c.save(update_fields=["state"])
            if rule.voice:
                items.append({"action": "voice", "text": "", "extra": {"voice": rule.voice_stem()}})
        if items:
            _queue(c, items, b, kind, rule.instant, run)
            Rule.objects.filter(pk=rule.pk).update(hits=F("hits") + 1)


def _follow_state(c):
    try:
        return zernio.is_follower(c.account.external_id, c.external_id)
    except Exception:
        return None  # unknown -> caller decides (fail open after a tap)


def _profile_url(c):
    return f"https://instagram.com/{c.account.username}" if c.account.username else ""


def _gate_first(c, rule, b, kind, comment_id, run):
    """Return True when the real message must wait (a follow request was queued instead)."""
    g = rule.follow_gate or {}
    st = _follow_state(c)
    if gate.decide(st, tapped=False) == "deliver":
        return False
    c.state.update(gate_rule=rule.id, gate_kind=kind)
    c.save(update_fields=["state"])
    text = engine.render(gate.pick(g.get("ask"), gate.DEFAULT_ASK), c)
    btns = gate.confirm_buttons(g, _profile_url(c))
    if kind in ("comment", "live"):
        # Instagram refuses buttons in a private reply to a non-follower: open with plain text, buttons come after the first message
        items = [{"action": "private_reply", "text": text + "\nبرای ادامه یک پیام بفرست", "comment_id": comment_id}]
        c.state["gate_btns"] = btns
        c.save(update_fields=["state"])
    else:
        items = [{"action": "dm", "text": text, "extra": {"buttons": btns}}]
    _queue(c, items, b, kind, rule.instant, run)
    Rule.objects.filter(pk=rule.pk).update(hits=F("hits") + 1)
    return True


def _gate_tap(c, rule, b, ev_id):
    g = rule.follow_gate or {}
    st = _follow_state(c)
    act = gate.decide(st, tapped=True)
    if act == "again":
        text = engine.render(gate.pick(g.get("again"), gate.DEFAULT_AGAIN), c)
        _queue(c, [{"action": "dm", "text": text, "extra": {"buttons": gate.confirm_buttons(g, _profile_url(c))}}], b, "dm", False)
        return
    c.state.pop("gate_rule", None)
    c.save(update_fields=["state"])
    msg = engine.render(engine.variant(rule.messages), c)
    parts = [x.strip() for x in msg.split("\n---\n") if x.strip()]
    items = []
    for i, part in enumerate(parts):
        extra = {}
        if i == len(parts) - 1:
            if rule.buttons:
                extra["buttons"] = rule.buttons
            if rule.attachment_url:
                extra["attachment"] = rule.attachment_url
        items.append({"action": "dm", "text": part, "extra": extra})
    if rule.buttons and rule.flow:
        c.state.update(flow_rule=rule.id, flow_btns=[x["title"] for x in rule.buttons])
        c.save(update_fields=["state"])
    if rule.voice:
        items.append({"action": "voice", "text": "", "extra": {"voice": rule.voice_stem()}})
    if items:
        _queue(c, items, b, "dm", rule.instant)


# ---------- send (pacer) ----------------------------------------------------
def _wa_sent(o, res):
    """Remember WhatsApp's message id so the mirror shows this send once, labelled bot/manual."""
    wid = res.get("id") if isinstance(res, dict) else None
    if not wid:
        return
    from inbox.models import WaMsg
    Outbound.objects.filter(pk=o.pk).update(extra={**(o.extra or {}), "wa_id": wid})
    WaMsg.objects.filter(wa_id=wid).update(via="manual" if o.manual else "bot")


def _send(o):
    c, acc = o.contact, o.contact.account
    x = o.extra or {}
    if o.action == "voice":
        stem = os.path.join("/srv/media", x["voice"])
        if acc.kind == "ig":
            zernio.send_dm(acc.external_id, c.conversation_id, "", attachment=f"{settings.PUBLIC_URL}/media/{x['voice']}.m4a", idem=f"out:{o.id}")
        elif acc.kind == "wa":
            _wa_sent(o, whatsapp.send_voice(c.external_id, stem + ".ogg"))
        else:
            telegram.send_voice(acc, c.external_id, stem + ".ogg")
        return
    if acc.kind == "ig":
        idem = f"out:{o.id}"
        if o.action == "private_reply":
            zernio.private_reply(o.comment_id, o.text, idem)
        elif o.action == "public_reply":
            zernio.public_reply(o.comment_id, o.text, idem)
        else:
            tag = "HUMAN_AGENT" if o.manual and not engine.window_open(c) else None
            zernio.send_dm(acc.external_id, c.conversation_id, o.text, x.get("buttons"), x.get("attachment"), tag, idem)
    elif acc.kind == "wa":
        text = o.text
        if x.get("buttons"):
            text += "\n" + "\n".join(f"{i + 1}) {b['title']}" + (f" — {b['url']}" if b.get("url") else "")
                                     for i, b in enumerate(x["buttons"]))
        if x.get("attachment"):
            text += "\n" + x["attachment"]
        _wa_sent(o, whatsapp.send(c.external_id, text))
    else:
        telegram.send(acc, c.external_id, o.text, x.get("buttons"))


def _typing(o):
    c, acc = o.contact, o.contact.account
    try:
        if acc.kind == "ig" and o.action == "dm" and c.conversation_id:
            zernio.mark_read(c.conversation_id)
            zernio.typing(c.conversation_id)
        elif acc.kind == "wa":
            if c.state.get("last_wa_msg"):
                whatsapp.read(c.external_id, c.state["last_wa_msg"])
            whatsapp.typing(c.external_id, max(1000, (o.due_at - timezone.now()).total_seconds() * 1000))
        elif acc.kind == "tg":
            telegram.typing(acc, c.external_id)
    except Exception:
        pass  # typing is cosmetic


@handler("pace")
def pace(_p):
    b = Behavior.load()
    now = timezone.now()
    if b.pause_until and b.pause_until <= now:
        b.paused, b.pause_until = False, None
        b.save(update_fields=["paused", "pause_until"])
    if b.paused:
        Outbound.objects.filter(status="pending", manual=False).update(status="held")
        return
    held = list(Outbound.objects.filter(status="held").order_by("due_at", "seq"))
    if held:
        t = humanize.next_open(now, b)
        for i, o in enumerate(held):
            o.due_at = t + timedelta(seconds=i * random.uniform(b.gap_min_s, b.gap_max_s) + 5)
            o.typing_at, o.typed, o.status = o.due_at - timedelta(seconds=8), False, "pending"
        Outbound.objects.bulk_update(held, ["due_at", "typing_at", "typed", "status"])
    # expire
    for o in Outbound.objects.filter(status="pending", deadline__lt=now):
        o.status, o.error = "expired", "زمان مجاز پاسخ گذشت — دستی جواب بده"
        o.save(update_fields=["status", "error"])
    # typing indicators
    for o in Outbound.objects.select_related("contact__account").filter(
            status="pending", typed=False, typing_at__lte=now, due_at__gt=now)[:20]:
        _typing(o)
        Outbound.objects.filter(pk=o.pk).update(typed=True)
    # one send per account per tick
    day_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    for acc in Account.objects.filter(active=True):
        with transaction.atomic():
            acc = Account.objects.select_for_update(skip_locked=True).filter(pk=acc.pk).first()
            if not acc:
                continue
            resting = acc.rest_until and acc.rest_until > now
            if acc.rest_until and not resting:
                acc.rest_until, acc.sent_since_rest = None, 0
                acc.save(update_fields=["rest_until", "sent_since_rest"])
            if acc.last_send_at and acc.last_send_at + timedelta(seconds=random.uniform(b.gap_min_s, b.gap_max_s)) > now:
                continue
            q = Outbound.objects.select_related("contact__account").filter(
                contact__account=acc, status="pending", due_at__lte=now)
            if resting:
                q = q.filter(manual=True)  # resting means resting: only the operator's own manual replies go out
            cap = b.wa_daily_cap if acc.kind == "wa" else b.daily_cap
            scope = Outbound.objects.filter(status="sent", manual=False, sent_at__gte=day_start)
            if acc.kind == "ig":  # Zernio's 10,000/month allowance is per team, so Instagram accounts share one daily ceiling
                cap = min(cap, ZERNIO_DAILY_MAX)
                scope = scope.filter(contact__account__kind="ig")
            else:
                scope = scope.filter(contact__account=acc)
            sent_today = scope.count()
            if sent_today >= cap:
                q = q.filter(manual=True)
            o = next((o for o in q.order_by("due_at", "seq")[:20]
                      if not Outbound.objects.filter(contact=o.contact, status="pending", run=o.run, seq__lt=o.seq).exists()), None)
            if not o:
                continue
            try:
                _send(o)
            except Retry as r:
                o.due_at = now + timedelta(seconds=r.seconds)
                o.save(update_fields=["due_at"])
                continue
            except Exception as e:
                o.status, o.error = "failed", str(e)[:500]
                o.save(update_fields=["status", "error"])
                if o.run_id:
                    Run.objects.filter(pk=o.run_id).update(status="failed")
                continue
            o.status, o.sent_at = "sent", now
            o.save(update_fields=["status", "sent_at"])
            if o.run_id:
                Run.objects.filter(pk=o.run_id).update(status="sent")
            acc.last_send_at = now
            if not o.manual:
                acc.sent_since_rest += 1
                if acc.sent_since_rest >= b.burst_size:
                    acc.rest_until = now + timedelta(minutes=random.uniform(b.rest_min_m, b.rest_max_m))
            acc.save(update_fields=["last_send_at", "sent_since_rest", "rest_until"])


@handler("sync")
def sync(_p):
    from automation.models import SeenEvent
    SeenEvent.objects.filter(created__lt=timezone.now() - timedelta(days=7)).delete()
    from publishing import service
    service.poll(zernio.get_post, timezone.now())
    try:
        zernio.reconcile(0)
    except Exception:  # noqa: BLE001  no key / offline: leave the flags as they are
        pass
