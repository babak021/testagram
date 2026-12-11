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
