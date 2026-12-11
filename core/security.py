"""Login brute-force lockout: 5 failures per IP+username -> 15 min lock (DB cache, no extra deps)."""
from django.contrib.auth import views as auth
from django.core.cache import cache
from django.http import HttpResponse

MAX_FAILS, LOCK_S = 5, 15 * 60


def _ip(request):
    # Caddy is the only proxy; it sets X-Forwarded-For with the real client first
    return (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR", "")).split(",")[0].strip()


class ThrottledLogin(auth.LoginView):
    redirect_authenticated_user = True

    def _keys(self):
        ip = _ip(self.request)
        user = (self.request.POST.get("username") or "").lower()[:64]
        return f"lf:ip:{ip}", f"lf:u:{user}"

    def post(self, request, *a, **kw):
        if any((cache.get(k) or 0) >= MAX_FAILS for k in self._keys()):
            return HttpResponse("تعداد تلاش‌های ناموفق زیاد است. ۱۵ دقیقه دیگر دوباره امتحان کنید.", status=429)
        return super().post(request, *a, **kw)

    def form_invalid(self, form):
        for k in self._keys():
            cache.set(k, (cache.get(k) or 0) + 1, LOCK_S)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete_many(list(self._keys()))
        return super().form_valid(form)


def to_int(v, default=None, hi=2_000_000_000):
    """Safe int for ids taken from the URL: ASCII/Persian digits only, bounded so it cannot overflow a database integer."""
    v = str(v or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    return int(v) if v.isascii() and v.isdigit() and int(v) <= hi else default


class NullByteGuard:
    """PostgreSQL text columns reject NUL (0x00); one in a search box or hand-made form would be a 500. Answer 400 instead."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if any("\x00" in v for src in (request.GET, request.POST) for vals in src.lists() for v in (vals[0], *vals[1])):
            return HttpResponse("Bad request", status=400, content_type="text/plain")
        return self.get_response(request)
