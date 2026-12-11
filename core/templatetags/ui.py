from django import template
from django.utils import timezone

register = template.Library()
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


@register.filter
def fa(v):
    return str(v).translate(_FA)


@register.filter
def rel(t):
    """Persian relative time: «حدود ۳ دقیقه دیگر» / «۵ دقیقه پیش»."""
    if not t:
        return ""
    s = int((t - timezone.now()).total_seconds())
    future, s = s > 0, abs(s)
    if s < 60:
        txt = f"{s} ثانیه"
    elif s < 3600:
        txt = f"{s // 60} دقیقه"
    elif s < 86400:
        txt = f"{s // 3600} ساعت"
    else:
        txt = f"{s // 86400} روز"
    return fa(("حدود " + txt + " دیگر") if future else (txt + " پیش"))


@register.filter
def hm(t):
    return fa(timezone.localtime(t).strftime("%H:%M")) if t else ""


KIND = {"ig": "IG", "wa": "WA", "tg": "TG"}


@register.filter
def badge(acc):
    return KIND.get(acc.kind, "")


def _g2j(gy, gm, gd):
    g = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    jm, jd = (1 + days // 31, 1 + days % 31) if days < 186 else (7 + (days - 186) // 30, 1 + (days - 186) % 30)
    return jy, jm, jd


@register.filter
def dd(t):
    """Date in the calendar chosen in settings (jalali | gregorian), Persian digits."""
    if not t:
        return ""
    from core.models import Setting
    t = timezone.localtime(t) if hasattr(t, "hour") and timezone.is_aware(t) else t
    y, m, d = (_g2j(t.year, t.month, t.day) if Setting.get("calendar", "jalali") == "jalali" else (t.year, t.month, t.day))
    return fa(f"{y}/{m:02d}/{d:02d}")


@register.filter
def fx(v):
    """Persian digits and decimal mark: 15.9 -> ۱۵٫۹ (only between digits, so sentence dots stay)."""
    import re
    return re.sub(r"(?<=\d)\.(?=\d)", "٫", str(v)).translate(_FA)


@register.filter
def dictget(d, k):
    return d.get(k, 0) if hasattr(d, "get") else 0


_KIND_FA = {"dm": "پیام مستقیم", "comment": "کامنت", "live": "کامنت لایو", "story_reply": "ریپلای استوری", "story_mention": "منشن استوری"}


@register.filter
def kindfa(k):
    return _KIND_FA.get(k, k)
