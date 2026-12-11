"""Pure decision logic: what to answer. No I/O here."""
import random
import re
from datetime import timedelta
from django.utils import timezone

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكۀة", "01234567890123456789یکهه")


def norm(s):
    return re.sub(r"[\u200c\u200f\u064b-\u0652]", "", s or "").translate(_FA).strip().lower()


def _hit(mode, k, t):
    k = norm(k)
    if not k:
        return False
    if mode == "exact":
        return t == k
    if mode == "word":
        return re.search(rf"(?<!\w){re.escape(k)}(?!\w)", t) is not None
    return k in t


def matches(rule, text):
    t = norm(text)
    if any(_hit(rule.match, x, t) for x in rule.exclude):
        return False
    return not rule.keywords or any(_hit(rule.match, k, t) for k in rule.keywords)


def pick(rules, trigger, text, media_id=""):
    c = sorted((r for r in rules if r.active and r.trigger == trigger and (not r.media_id or r.media_id == media_id)),
               key=lambda r: not r.media_id)
    hit = next((r for r in c if matches(r, text)), None)
    if hit or trigger not in ("dm", "welcome"):
        return hit
    if trigger == "welcome":
        return pick(rules, "dm", text, media_id)
    return next((r for r in rules if r.active and r.trigger == "default"), None)


def window_open(contact, at=None):
    if contact.account.kind in ("tg", "wa"):
        return True
    return bool(contact.last_inbound) and (at or timezone.now()) - contact.last_inbound < timedelta(hours=24)


def variant(xs):
    xs = [x for x in xs if x.strip()]
    return random.choice(xs) if xs else ""


def render(t, c):
    return t.replace("{{name}}", c.name or "").replace("{{username}}", c.username or "")


def reminder_for(rule, contact):
    """Text for someone who triggers an already-answered campaign again. Empty rule.reminders -> built-in defaults."""
    from .suggest import S
    return render(variant(rule.reminders or S["reminder"]), contact)
