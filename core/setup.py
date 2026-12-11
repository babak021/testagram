"""First-run setup: admin user + page name + optional logo. Open only while no user exists,
and only with the SETUP_TOKEN from .env (prevents a stranger claiming a fresh install)."""
import hmac
import re
import uuid
from django import forms
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from .models import Setting

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{2,31}$")
SPECIAL = r"""!@#$%^&*()_+\-=\[\]{};':"\\|,.<>/?`~"""


def password_problems(pw):
    """Return list of unmet rules (Persian). Empty list = valid."""
    p = []
    if len(pw) < 8:
        p.append("حداقل ۸ کاراکتر")
    if not pw.isascii() or " " in pw:
        p.append("فقط حروف و علائم انگلیسی، بدون فاصله")
    if not re.search(r"[A-Z]", pw):
        p.append("حداقل یک حرف بزرگ انگلیسی")
    if not re.search(r"[a-z]", pw):
        p.append("حداقل یک حرف کوچک انگلیسی")
    if not re.search(r"\d", pw):
        p.append("حداقل یک عدد")
    if not re.search(f"[{re.escape(SPECIAL)}]", pw):
        p.append("حداقل یک کاراکتر خاص مثل ! @ # $")
    return p


class StrongPasswordValidator:
    """Django validator so `changepassword` follows the same rules."""
    def validate(self, password, user=None):
        p = password_problems(password)
        if p:
            raise ValidationError("رمز عبور: " + "، ".join(p))

    def get_help_text(self):
        return "حداقل ۸ کاراکتر انگلیسی با حرف بزرگ، حرف کوچک، عدد و کاراکتر خاص"


LOGO_MAGIC = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}


class SetupForm(forms.Form):
    page_name = forms.CharField(label="نام پیج", max_length=60)
    username = forms.CharField(label="نام کاربری", max_length=32)
    password = forms.CharField(label="رمز عبور", widget=forms.PasswordInput(render_value=True))
    password2 = forms.CharField(label="تکرار رمز عبور", widget=forms.PasswordInput(render_value=True))
    logo = forms.FileField(label="لوگو (اختیاری)", required=False)

    def clean_username(self):
        u = self.cleaned_data["username"].strip()
        if not USERNAME_RE.match(u):
            raise ValidationError("فقط حروف انگلیسی، عدد و . _ - ؛ ۳ تا ۳۲ کاراکتر و شروع با حرف")
        return u

    def clean_password(self):
        pw = self.cleaned_data["password"]
        p = password_problems(pw)
        if p:
            raise ValidationError("، ".join(p))
        return pw

    def clean_logo(self):
        f = self.cleaned_data.get("logo")
        if not f:
            return None
        if f.size > 2 * 1024 * 1024:
            raise ValidationError("حداکثر حجم لوگو ۲ مگابایت است")
        head = f.read(12)
        f.seek(0)
        ext = next((e for m, e in LOGO_MAGIC.items() if head.startswith(m)), None)
        if ext == "webp" and head[8:12] != b"WEBP":
            ext = None
        if not ext:
            raise ValidationError("فقط PNG، JPG یا WEBP")
        f.ext = ext
        return f

    def clean(self):
        d = super().clean()
        if d.get("password") and d.get("password2") and d["password"] != d["password2"]:
            self.add_error("password2", "تکرار رمز با رمز یکسان نیست")
        return d


_done = False


def setup_open():
    global _done
    if _done:
        return False
    _done = User.objects.exists()
    return not _done


def _token_ok(request):
    tok = settings.SETUP_TOKEN
    given = request.GET.get("t") or request.POST.get("t") or request.session.get("setup_t", "")
    if tok and hmac.compare_digest(tok, given):
        request.session["setup_t"] = given
        return True
    return False


def setup(request):
    if not setup_open():
        raise Http404
    if not _token_ok(request):
        return render(request, "setup_locked.html", status=403)
    f = SetupForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and f.is_valid():
        d = f.cleaned_data
        try:
            with transaction.atomic():
                Setting.objects.create(key="setup_done", value="1")  # PK: only one winner
                User.objects.create_superuser(d["username"], "", d["password"])
                Setting.put("page_name", d["page_name"].strip())
                if d["logo"]:
                    name = f"brand/{uuid.uuid4().hex}.{d['logo'].ext}"
                    import os
                    os.makedirs(f"{settings.MEDIA_ROOT}/brand", exist_ok=True)
                    with open(f"{settings.MEDIA_ROOT}/{name}", "wb") as out:
                        for ch in d["logo"].chunks():
                            out.write(ch)
                    Setting.put("logo", f"/media/{name}")
        except IntegrityError:
            raise Http404
        request.session.pop("setup_t", None)
        return redirect("login")
    return render(request, "setup.html", {"f": f})


class SetupMiddleware:
    """While no user exists, every page goes to /setup/ (hooks and static excluded)."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        p = request.path
        if not p.startswith(("/setup/", "/static/", "/media/", "/hooks/")) and setup_open():
            return redirect("/setup/")
        return self.get_response(request)
