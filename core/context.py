import hashlib
from pathlib import Path
from django.conf import settings

_css = Path(__file__).resolve().parent.parent / "static/css/app.css"
ASSET_V = hashlib.md5(_css.read_bytes(), usedforsecurity=False).hexdigest()[:8]  # changes with every CSS edit: no stale browser cache
import datetime as dt
from django.utils import timezone
from .models import Notice, Setting


_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _badge(n):
    return "" if not n else "۹۹+" if n > 99 else str(n).translate(_FA)


def _unread_p():
    from inbox.views import unread_counts
    try:
        out = {}
        for (p, _), n in unread_counts().items():
            out[p] = out.get(p, 0) + n
        return out
    except Exception:  # noqa: BLE001 - a badge must never take a page down
        return {}


PLATS = (("ig", "اینستاگرام"), ("wa", "واتس‌اپ"), ("tg", "تلگرام"))


def conn_state(live=False):
    """[(kind, label, connected, detail)]. Page render reads the DB/cache only; `live=True` (polling endpoint) also asks Zernio and the WhatsApp sidecar."""
    from django.core.cache import cache
    from channels_.models import Account
    if live:
        wa = cache.get("conn_wa")
        if wa is None:
            try:
                from channels_ import whatsapp
                wa = whatsapp.status().get("status") == "open"
            except Exception:  # noqa: BLE001 - sidecar down means not connected
                wa = False
            cache.set("conn_wa", wa, 10)
        try:
            from channels_ import zernio
            zernio.reconcile()
        except Exception:  # noqa: BLE001 - keep the last known state
            pass
    else:
        wa = cache.get("conn_wa")
    accs = list(Account.objects.order_by("id"))
    out = []
    for k, label in PLATS:
        mine = [a for a in accs if a.kind == k]
        ok = any(a.active for a in mine) if wa is None or k != "wa" else bool(wa) and bool(mine)
        out.append((k, label, ok, "، ".join(f"@{a.username}" if a.username else label for a in mine if a.active) or label))
    return out


def globals(request):
    s = dict(Setting.objects.filter(key="billing_due", secret=False).values_list("key", "value"))
    from channels_.models import Account
    page = next((a for k in ("ig", "tg", "wa") for a in Account.objects.filter(kind=k, active=True).order_by("id")[:1] if a.username), None)   # the connected page names the panel
    extra = {}
    if request.user.is_authenticated:
        now = timezone.now()
        items = list(Notice.objects.filter(read=False).exclude(expires__lt=now)[:20])
        due = s.get("billing_due")
        try:
            left = (dt.date.fromisoformat(due) - timezone.localdate()).days if due else None
        except ValueError:
            left = None
        if left is not None and left <= 7:
            txt = "موعد پرداخت ماهانه گذشته است" if left < 0 else "امروز موعد پرداخت ماهانه است" if left == 0 else f"{str(left).translate(_FA)} روز تا موعد پرداخت ماهانه"
            items.insert(0, Notice(kind="billing", title=txt, body="برای ادامهٔ خدمات، پرداخت را انجام دهید.", created=now))
        extra = {"HEADER_CONN": conn_state(), "NOTICES": items, "NOTICE_N": len(items), "UNREAD_P": _unread_p()}
    return {**extra, "ASSET_V": ASSET_V, "PUBLIC_URL": settings.PUBLIC_URL,
            "PAGE_NAME": (page.username if page else "") or "دایرکت", "LOGO": (page.avatar if page and page.avatar.startswith("https://") else "")}
