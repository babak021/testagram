"""Campaign export / import (one JSON file). An imported file is untrusted input: every field is re-validated, nothing is executed."""
import base64
import binascii
import datetime as dt
import os
import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from automation import engine, voice
from automation.models import Rule
from channels_.models import Account

FORMAT, VERSION = "direct-campaigns", 1
MAX_BYTES, MAX_RULES, MAX_VOICE = 25 * 1024 * 1024, 500, 4 * 1024 * 1024
IG_ONLY = {"comment", "live", "story_reply", "story_mention"}
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_url = URLValidator(schemes=["http", "https"])


def fa(n):
    return str(n).translate(_FA)


# ---------- export ----------------------------------------------------------
def _voice_b64(r):
    stem = r.voice_stem()
    p = os.path.join(settings.MEDIA_ROOT, stem + ".m4a") if stem else ""
    try:
        if p and os.path.getsize(p) <= MAX_VOICE:
            with open(p, "rb") as f:
                return base64.b64encode(f.read()).decode()
    except OSError:
        pass
    return ""


def export(rules):
    items = [{"name": r.name, "account": {"kind": r.account.kind, "username": r.account.username}, "trigger": r.trigger, "keywords": r.keywords,
              "media_id": r.media_id, "public_replies": r.public_replies, "messages": r.messages, "attachment_url": r.attachment_url,
              "buttons": r.buttons, "flow": r.flow, "reminders": r.reminders, "require_follow": r.require_follow,
              "follow_gate": {k: v for k, v in (r.follow_gate or {}).items() if k != "verified"}, "instant": r.instant, "active": r.active,
              "voice_m4a": _voice_b64(r)} for r in rules]
    return {"format": FORMAT, "version": VERSION, "exported": timezone.now().isoformat(), "campaigns": items}


# ---------- validation ------------------------------------------------------
def _s(v, n, what, blank=True):
    if not isinstance(v, str) or len(v.strip()) > n or (not blank and not v.strip()):
        raise ValueError(f"{what} نامعتبر است")
    return v.strip()


def _strs(v, what, items, chars, least=0):
    if not isinstance(v, list) or not least <= len([x for x in v if isinstance(x, str) and x.strip()]) <= items:
        raise ValueError(f"{what} نامعتبر است")
    return [_s(x, chars, what) for x in v if isinstance(x, str) and x.strip()]


def _buttons(v, what="دکمه‌ها"):
    if not isinstance(v, list) or len(v) > 3:
        raise ValueError(f"{what} نامعتبر است")
    out = []
    for b in v:
        if not isinstance(b, dict):
            raise ValueError(f"{what} نامعتبر است")
        t, u = _s(b.get("title"), 20, what, blank=False), b.get("url") or ""
        if u:
            u = _s(u, 500, what)
            try:
                _url(u)
            except ValidationError:
                raise ValueError("لینک دکمه نامعتبر است")
        out.append({"title": t, **({"url": u} if u else {"payload": t})})
    return out


def _texts(v, what, cap_parts):
    xs = _strs(v, what, 5, 6000, least=0)
    for x in xs:
        for part in x.split("\n---\n"):
            if len(part) > cap_parts:
                raise ValueError(f"{what} بیش از حد طولانی است")
    return xs


def clean_item(raw, accs):
    if not isinstance(raw, dict):
        raise ValueError("ساختار کمپین نامعتبر است")
    name = _s(raw.get("name"), 80, "نام", blank=False)
    trigger = raw.get("trigger")
    if trigger not in dict(Rule.TRIGGERS):
        raise ValueError("نوع کمپین ناشناخته است")
    spec = raw.get("account") if isinstance(raw.get("account"), dict) else {}
    kind, uname = spec.get("kind"), spec.get("username") if isinstance(spec.get("username"), str) else ""
    same = [a for a in accs if a.kind == kind]
    if not same:
        raise ValueError("اکانتی از این نوع در این پنل وصل نیست")
    exact = next((a for a in same if uname and a.username == uname), None)
    acc = exact or same[0]
    if trigger in IG_ONLY and acc.kind != "ig":
        raise ValueError("این نوع کمپین فقط برای اینستاگرام است")
    buttons = _buttons(raw.get("buttons", []))
    msgs = _texts(raw.get("messages"), "متن دایرکت", 640 if buttons else 1000)
    if not msgs:
        raise ValueError("متن دایرکت ندارد")
    flow = raw.get("flow", {})
    if not isinstance(flow, dict) or len(flow) > 20:
        raise ValueError("مراحل نامعتبر است")
    steps = {}
    for k, s in flow.items():
        if not isinstance(s, dict):
            raise ValueError("مراحل نامعتبر است")
        steps[_s(k, 20, "عنوان مرحله", blank=False)] = {"text": _s(s.get("text"), 1000, "متن مرحله", blank=False), "buttons": _buttons(s.get("buttons", []), "دکمهٔ مرحله")}
    titles = {engine.norm(b["title"]) for b in buttons + [b for s in steps.values() for b in s["buttons"]] if not b.get("url")}
    if any(engine.norm(k) not in titles for k in steps):
        raise ValueError("مرحله‌ای دکمهٔ هم‌نام ندارد")
    follow = bool(raw.get("require_follow"))
    if follow and acc.kind != "ig":
        raise ValueError("شرط فالو فقط برای اینستاگرام است")
    g = raw.get("follow_gate") if isinstance(raw.get("follow_gate"), dict) else {}
    gate = {"ask": _strs(g.get("ask", []), "متن شرط فالو", 5, 1000), "again": _strs(g.get("again", []), "متن شرط فالو", 5, 1000),
            "profile": _s(g.get("profile", ""), 20, "پروفایل"), "i_followed": _s(g.get("i_followed", ""), 20, "دکمهٔ فالو")} if follow else {}
    att = raw.get("attachment_url") or ""
    if att:
        att = _s(att, 200, "پیوست")
        try:
            _url(att)
        except ValidationError:
            raise ValueError("لینک پیوست نامعتبر است")
    want = (raw.get("media_id") if isinstance(raw.get("media_id"), str) else "").strip()[:64] if trigger in ("comment", "live") else ""
    mid = want if exact and not Rule.objects.filter(account=acc, media_id=want).exists() else ""
    return dict(account=acc, name=name, trigger=trigger, keywords=_strs(raw.get("keywords", []), "کلمات کلیدی", 50, 60), media_id=mid,
                public_replies=_strs(raw.get("public_replies", []), "ریپلای", 5, 300), messages=msgs, attachment_url=att, buttons=buttons,
                flow=steps, reminders=_strs(raw.get("reminders", []), "یادآوری", 5, 1000), require_follow=follow, follow_gate=gate,
                instant=bool(raw.get("instant")), active_in=bool(raw.get("active")) and not (want and not mid), needs_post=bool(want and not mid)), raw.get("voice_m4a") or ""


def _attach_voice(rule, b64):
    if len(b64) > MAX_VOICE * 4 // 3 + 8:
        return "ویس بزرگ‌تر از حد مجاز بود"
    try:
        blob = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return "ویس نامعتبر بود"
    rel = f"voice/{uuid.uuid4().hex}.src"
    full = os.path.join(settings.MEDIA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(blob)
    secs = voice.duration(full)
    try:
        if secs is None or secs > voice.MAX_S:
            raise ValueError
        rule.voice_s = voice.convert(full, os.path.splitext(full)[0])
    except Exception:  # noqa: BLE001 - a bad clip must not stop the campaign itself
        for p in (full, os.path.splitext(full)[0] + ".m4a", os.path.splitext(full)[0] + ".ogg"):
            try:
                os.remove(p)
            except OSError:
                pass
        return "ویس پذیرفته نشد"
    rule.voice.name = rel
    rule.save(update_fields=["voice", "voice_s"])
    return ""


def import_rules(data, active=False):
    """-> {"added": n, "skipped": [(name, reason)], "notes": [...]} ; raises ValueError for a file that is not a campaign export."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("این فایل پشتیبان کمپین‌های پنل نیست")
    if data.get("version") != VERSION:
        raise ValueError("نسخهٔ فایل پشتیبانی نمی‌شود")
    items = data.get("campaigns")
    if not isinstance(items, list) or len(items) > MAX_RULES:
        raise ValueError("فهرست کمپین‌ها نامعتبر است یا بیش از حد بزرگ است")
    accs, res = list(Account.objects.all()), {"added": 0, "skipped": [], "notes": []}
    for raw in items:
        label = raw.get("name") if isinstance(raw, dict) and isinstance(raw.get("name"), str) else "؟"
        try:
            f, vb = clean_item(raw, accs)
        except ValueError as e:
            res["skipped"].append((label[:40], str(e)))
            continue
        if Rule.objects.filter(account=f["account"], name=f["name"], trigger=f["trigger"]).exists():
            res["skipped"].append((f["name"], "کمپینی با همین نام و نوع از قبل هست"))
            continue
        was_on, need = f.pop("active_in"), f.pop("needs_post")
        on = bool(active and was_on)
        r = Rule.objects.create(active=on, **f)
        if need:
            res["notes"].append(f"«{r.name}»: پست مقصد در این پنل پیدا نشد؛ کمپین خاموش اضافه شد، پست را دوباره انتخاب کنید")
        if vb:
            note = _attach_voice(r, vb)
            if note:
                res["notes"].append(f"«{r.name}»: {note}")
        res["added"] += 1
    return res
