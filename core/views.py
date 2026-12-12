import os
import re
import uuid
from datetime import timedelta, datetime
from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from automation import engine, flow as flowmod, voice
from automation.models import Contact, Outbound, Rule
from channels_ import telegram, whatsapp, zernio
from channels_.models import LIMITS, Account
from core.models import Behavior, Setting
from core.security import to_int
from publishing import service
from publishing.models import ScheduledPost


def _lines(s):
    return [x.strip() for x in (s or "").splitlines() if x.strip()]


# ---------- dashboard -------------------------------------------------------
def _crm_summary():
    """(total customers, new in 7 days, follow-ups due); never lets the CRM break the dashboard."""
    try:
        from crm.models import Profile
        from django.db.models import Min
        now = timezone.now()
        total = Contact.objects.count()
        new = Contact.objects.annotate(f=Min("inbound__created")).filter(f__gte=now - timedelta(days=7)).count()
        return total, new, Profile.objects.filter(follow_at__lte=timezone.localdate()).count()
    except Exception:  # noqa: BLE001
        return 0, 0, 0


def _inbox_unread():
    """(total, {platform: n}) for the dashboard tile; never lets the inbox break the dashboard."""
    from inbox.views import unread_counts
    try:
        c = unread_counts()
    except Exception:  # noqa: BLE001
        return 0, {}
    by = {}
    for (p, _g), n in c.items():
        by[p] = by.get(p, 0) + n
    return sum(by.values()), by


@login_required
def dashboard(request):
    now = timezone.now()
    day = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = Outbound.objects.filter(status="sent", sent_at__gte=day).count()
    sent_yday = Outbound.objects.filter(status="sent", sent_at__gte=day - timedelta(days=1), sent_at__lt=day).count()
    accs = list(Account.objects.all())
    on = {k: any(a.kind == k and a.active for a in accs) for k in ("ig", "tg", "wa")}
    from insights.models import PostStat
    week = list(PostStat.objects.filter(published_at__gte=now - timedelta(days=7)).values_list("reach", flat=True))
    ctx = {
        "b": Behavior.load(), "sent_today": sent_today, "delta": sent_today - sent_yday,
        "queued": Outbound.objects.filter(status__in=["pending", "held"]).count(),
        "new_contacts": Contact.objects.filter(inbound__created__gte=day).distinct().count(),
        "accounts": accs, "now": now,
        "recent": Outbound.objects.select_related("contact__account").order_by("-created")[:6],
        "rules_n": Rule.objects.filter(active=True, account__kind="ig").count(),
        "sched_n": ScheduledPost.objects.filter(status="scheduled").count(),
        "ig_on": on["ig"], "tg_on": on["tg"], "wa_on": on["wa"],
        "week_posts": len(week), "week_reach": sum(week),
        "upcoming": ScheduledPost.objects.filter(status="scheduled").order_by("due_at")[:3],
        "inbox_unread": _inbox_unread(),
        "crm": _crm_summary(),
    }
    return render(request, "dashboard.html", ctx)


@login_required
@require_POST
def pause(request):
    b = Behavior.load()
    mins = request.POST.get("for")
    if mins == "resume":
        b.paused, b.pause_until = False, None
    else:
        b.paused = True
        b.pause_until = timezone.now() + timedelta(minutes=int(mins)) if mins and mins.isdigit() else None
    b.save(update_fields=["paused", "pause_until"])
    return redirect(request.POST.get("next") or "dashboard")


# ---------- rules -----------------------------------------------------------
CTYPES = {"post": ("پست", ["comment", "live"]), "story": ("استوری", ["story_reply", "story_mention"]),
          "direct": ("دایرکت", ["dm", "welcome", "default"])}


def ctype_of(trigger):
    return next((k for k, (_, ts) in CTYPES.items() if trigger in ts), "direct")


class RuleForm(forms.ModelForm):
    ctype = forms.ChoiceField(label="نوع کمپین", choices=[(k, v[0]) for k, v in CTYPES.items()], widget=forms.RadioSelect, initial="direct")
    keywords_t = forms.CharField(label="کلمات کلیدی (هر خط یکی)", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    reminder_t = forms.CharField(required=False, widget=forms.HiddenInput)
    messages_t = forms.CharField(label="متن دایرکت", widget=forms.Textarea(attrs={"rows": 6}), error_messages={"required": "متن دایرکت را بنویسید"})
    public_t = forms.CharField(label="متن ریپلی زیر کامنت", required=False, widget=forms.Textarea(attrs={"rows": 4}))
    buttons_t = forms.CharField(label="دکمه‌ها (هر خط: عنوان | لینک)", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    gate_ask_t = forms.CharField(required=False, widget=forms.HiddenInput)
    gate_again_t = forms.CharField(required=False, widget=forms.HiddenInput)
    gate_profile = forms.CharField(required=False, max_length=20, widget=forms.HiddenInput)
    gate_btn = forms.CharField(required=False, max_length=20, widget=forms.HiddenInput)
    flow_t = forms.CharField(label="مراحل بعدی (جریان چندمرحله‌ای)", required=False, widget=forms.Textarea(attrs={"rows": 8}))

    class Meta:
        model = Rule
        fields = ["name", "account", "trigger", "media_id", "voice", "require_follow", "active"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["account"].empty_label = "انتخاب اکانت"
        self.fields["account"].queryset = Account.objects.filter(kind="ig")   # WhatsApp/Telegram have their own template builder
        self.fields["voice"].widget = forms.FileInput(attrs={"accept": "audio/*,.m4a,.aac,.mp3,.wav,.ogg,.opus,.mp4"})
        self.fields["media_id"].label = "پست انتخاب‌شده"
        for k, ph in (("name", "مثلاً: قیمت زیر پست"), ("keywords_t", "قیمت\nلیست"), ("messages_t", "سلام {{name}} 👋\nلیست قیمت برایت ارسال شد"),
                      ("buttons_t", "قیمت‌ها\nسایت ما | https://example.com"), ("flow_t", "[قیمت‌ها]\nلیست قیمت اینجاست\n- سفارش | https://example.com/order")):
            self.fields[k].widget.attrs["placeholder"] = ph
        self.fields["media_id"].widget.attrs.update(dir="ltr", spellcheck="false")
        self.fields["media_id"].widget.attrs.update(placeholder="یا شناسهٔ پست را اینجا بنویسید", **{"aria-label": "شناسهٔ پست"})
        self._old_voice = self.instance.voice_stem() if self.instance.pk else ""
        r = self.instance
        if r.pk:
            self.fields["ctype"].initial = ctype_of(r.trigger)
            self.fields["keywords_t"].initial = "\n".join(r.keywords)
            self.fields["reminder_t"].initial = "\n===\n".join(r.reminders)
            self.fields["messages_t"].initial = "\n===\n".join(r.messages)
            self.fields["public_t"].initial = "\n===\n".join(r.public_replies)
            self.fields["buttons_t"].initial = "\n".join(f"{b['title']} | {b.get('url', '')}" for b in r.buttons)
            self.fields["flow_t"].initial = flowmod.dump(r.flow)
            g = r.follow_gate or {}
            self.fields["gate_ask_t"].initial = "\n===\n".join(g.get("ask", []))
            self.fields["gate_again_t"].initial = "\n===\n".join(g.get("again", []))
            self.fields["gate_profile"].initial, self.fields["gate_btn"].initial = g.get("profile", ""), g.get("i_followed", "")

    def clean_voice(self):
        v = self.cleaned_data.get("voice")
        if v and isinstance(v, UploadedFile):
            import os, tempfile
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                for ch in v.chunks():
                    tmp.write(ch)
            try:
                secs = voice.duration(tmp.name)
            finally:
                os.unlink(tmp.name)
            v.seek(0)
            if secs is None:
                raise ValidationError("فایل صوتی معتبر نیست")
            if secs > voice.MAX_S:
                raise ValidationError("ویس حداکثر ۲ دقیقه می‌تواند باشد")
        return v

    def clean_messages_t(self):
        xs = [m.strip() for m in self.cleaned_data["messages_t"].replace("\r", "").split("\n===\n") if m.strip()]
        if not xs:
            raise ValidationError("حداقل یک متن لازم است")
        if len(xs) > 5:
            raise ValidationError("حداکثر ۵ نسخه")
        has_btn = bool(self.data.get("buttons_t", "").strip())
        cap = 640 if has_btn else 1000
        for x in xs:
            for part in x.split("\n---\n"):
                if len(part) > cap:
                    raise ValidationError(f"هر متن دایرکت حداکثر {cap} حرف است{' (چون دکمه دارد)' if has_btn else ''}")
        return xs

    def clean_public_t(self):
        xs = [m.strip() for m in self.cleaned_data["public_t"].replace("\r", "").split("\n===\n") if m.strip()]
        if len(xs) > 5:
            raise ValidationError("حداکثر ۵ نسخه")
        if any(len(x) > 300 for x in xs):
            raise ValidationError("ریپلی زیر کامنت حداکثر ۳۰۰ حرف است")
        return xs

    def _variants(self, key):
        xs = [m.strip() for m in self.cleaned_data.get(key, "").replace("\r", "").split("\n===\n") if m.strip()]
        if len(xs) > 5:
            raise ValidationError("حداکثر ۵ نسخه")
        return xs

    def clean_media_id(self):
        mid = (self.cleaned_data.get("media_id") or "").strip()
        if mid and Rule.objects.filter(account_id=self.data.get("account") or None, media_id=mid).exclude(pk=self.instance.pk).exists():
            raise ValidationError("این پست از قبل کمپین دارد. هر پست فقط یک کمپین می‌تواند داشته باشد")
        return mid

    def clean_reminder_t(self):
        return self._variants("reminder_t")

    def clean_gate_ask_t(self):
        return self._variants("gate_ask_t")

    def clean_gate_again_t(self):
        return self._variants("gate_again_t")

    def clean_flow_t(self):
        try:
            return flowmod.parse(self.cleaned_data["flow_t"])
        except ValueError as e:
            raise ValidationError(str(e))

    def clean_buttons_t(self):
        out = []
        for line in _lines(self.cleaned_data["buttons_t"]):
            t, _, u = (x.strip() for x in line.partition("|"))
            if u and not u.startswith(("http://", "https://")):
                raise ValidationError("لینک دکمه باید با http شروع شود")
            out.append({"title": t[:20], **({"url": u} if u else {"payload": t[:20]})})
        if len(out) > 3:
            raise ValidationError("حداکثر ۳ دکمه")
        return out

    def clean(self):
        d = super().clean()
        if d.get("ctype") and d.get("trigger") and d["trigger"] not in CTYPES[d["ctype"]][1]:
            self.add_error("trigger", "این نوع پیام با نوع کمپین جور نیست")
        if d.get("ctype") == "post" and d.get("account") and d["account"].kind != "ig":
            self.add_error("account", "کمپین پست فقط برای اینستاگرام است")
        if d.get("require_follow") and d.get("account") and d["account"].kind != "ig":
            self.add_error("require_follow", "شرط فالو فقط برای اینستاگرام است (تلگرام و واتس‌اپ رابطهٔ فالو ندارند)")
        if d.get("ctype") == "story" and d.get("account") and d["account"].kind != "ig":
            self.add_error("account", "کمپین استوری فقط برای اینستاگرام است")
        btns = list(d.get("buttons_t") or []) + [b for s in (d.get("flow_t") or {}).values() for b in s["buttons"]]
        titles = {engine.norm(b["title"]) for b in btns if not b.get("url")}
        for k in (d.get("flow_t") or {}):
            if engine.norm(k) not in titles:
                self.add_error("flow_t", f"مرحلهٔ «{k}» دکمه‌ای با همین عنوان ندارد")
        return d

    def save(self, commit=True):
        r = super().save(commit=False)
        d = self.cleaned_data
        r.keywords, r.exclude, r.match, r.repeat = _lines(d["keywords_t"]), [], "contains", "once"
        r.reminders = d["reminder_t"]
        r.messages, r.public_replies, r.buttons, r.flow = d["messages_t"], d["public_t"], d["buttons_t"], d["flow_t"]
        r.follow_gate = {"ask": d["gate_ask_t"], "again": d["gate_again_t"], "profile": d["gate_profile"].strip(), "i_followed": d["gate_btn"].strip()} if r.require_follow else {}
        if r.trigger not in ("comment", "live"):
            r.media_id = ""
        if commit:
            r.save()
            new = r.voice_stem()
            if self._old_voice and self._old_voice != new:
                voice.remove(os.path.join(settings.MEDIA_ROOT, self._old_voice))
            if new and new != self._old_voice:
                try:
                    r.voice_s = voice.convert(r.voice.path, os.path.join(settings.MEDIA_ROOT, new))
                except Exception:
                    r.voice.delete(save=False)
                    r.voice, r.voice_s = "", 0
                    r.save(update_fields=["voice", "voice_s"])
                    raise ValidationError("تبدیل ویس ناموفق بود")
                r.save(update_fields=["voice_s"])
            elif not new:
                r.voice_s = 0
                r.save(update_fields=["voice_s"])
        return r


@login_required
def rules(request):
    """/rules/ = campaigns of one kind (the builder list). /rules/posts/ = every post of the account, with its campaigns."""
    Rule.wake()
    t = request.GET.get("type")
    t = t if t in CTYPES else "post"
    ig = Rule.objects.filter(account__kind="ig")
    counts = {k: ig.filter(trigger__in=v[1]).count() for k, v in CTYPES.items()}
    rs = ig.select_related("account").filter(trigger__in=CTYPES[t][1])
    return render(request, "rules.html", {"rules": rs, "saved": to_int(request.GET.get("saved"), 0), "has_accounts": Account.objects.exists(), "b": Behavior.load(),
                                          "tab": t, "tabs": [(k, v[0], counts[k]) for k, v in CTYPES.items()], "section": "campaigns"})


@login_required
def rule_posts(request):
    accs = list(Account.objects.filter(kind="ig"))
    acc = next((a for a in accs if str(a.pk) == request.GET.get("account")), accs[0] if accs else None)
    by_media = {}
    for r in Rule.objects.filter(trigger__in=["comment", "live"], account=acc) if acc else []:
        by_media.setdefault(r.media_id or "*", []).append(r)
    return render(request, "rule_posts.html", {"accs": accs, "acc": acc, "has_accounts": bool(accs), "section": "posts",
                                               "only": request.GET.get("only") == "campaign",
                                               "n_rules": sum(len(v) for k, v in by_media.items() if k != "*"),
                                               "general": by_media.get("*", [])})


@login_required
def rule_posts_data(request, account_id):
    """JSON for the grid: every post with the campaigns bound to it (id match), loaded async so a slow Zernio never blocks the page."""
    Rule.wake()
    acc = get_object_or_404(Account, pk=account_id, kind="ig")
    if request.GET.get("sync") == "1":  # the page's refresh button: pull native Instagram posts first; failure must not hide the list
        try:
            zernio.sync_external(acc.external_id)
            from insights import sync as isync
            isync.sync_posts(acc)  # also removes posts Instagram no longer lists
        except Exception:
            pass
    try:
        rows = zernio.content(acc.external_id)
    except Exception as e:
        return JsonResponse({"error": str(e)[:200], "rows": []})
    bound = {}
    for r in Rule.objects.filter(account=acc, trigger__in=["comment", "live"]).exclude(media_id=""):
        bound.setdefault(r.media_id, []).append({"id": r.pk, "name": r.name, "active": r.active, "hits": r.hits, "until": r.resume_at.isoformat() if r.resume_at else ""})
    have = {x["id"] for x in rows}
    from insights.models import PostStat
    known = set(PostStat.objects.filter(account=acc, ext_id__in=list(bound)).values_list("ext_id", flat=True))
    for mid in bound:  # an old post beyond the listing window: show it only while Instagram still reports it (deleted/archived ones are dropped by the sync)
        if mid not in have and mid in known:
            rows.append({"id": mid, "kind": "post", "trial": False, "status": "published", "title": "(پست خارج از فهرست)", "thumb": "", "url": "", "at": ""})
    for x in rows:
        x["rules"] = bound.get(x["id"], [])
    return JsonResponse({"rows": rows, "at": timezone.now().isoformat()})


@login_required
@require_POST
def rule_switch(request, pk):
    """Campaign on/off. mode: on | off | hours (off for N hours, then it turns itself on)."""
    r = get_object_or_404(Rule, pk=pk)
    mode = request.POST.get("mode", "")
    if mode not in ("on", "off", "hours"):
        return JsonResponse({"ok": False, "msg": "درخواست نامعتبر"}, status=400)
    until = None
    if mode == "hours":
        try:
            hrs = float(request.POST.get("hours", ""))
        except ValueError:
            return JsonResponse({"ok": False, "msg": "مدت را به ساعت بنویسید"}, status=400)
        if not 0.1 <= hrs <= 24 * 365:
            return JsonResponse({"ok": False, "msg": "مدت باید بین ۶ دقیقه و یک سال باشد"}, status=400)
        until = timezone.now() + timedelta(hours=hrs)
    r.active, r.resume_at = (mode == "on"), until
    r.save(update_fields=["active", "resume_at"])
    return JsonResponse({"ok": True, "active": r.active, "until": until.isoformat() if until else ""})


def _preview_ctx(r):
    return {"msgs": r.messages[:1] if r else [], "buttons": r.buttons if r else []}


@login_required
@never_cache
def rule_edit(request, pk=None):
    r = get_object_or_404(Rule, pk=pk) if pk else None
    if r and r.account.kind in CHAN_KIND:
        return redirect(f"/{CHAN_KIND[r.account.kind]}/templates/{r.pk}/")
    t = request.GET.get("type")
    init = {"ctype": t, "trigger": CTYPES[t][1][0]} if not r and t in CTYPES else {}
    if not r and request.GET.get("media_id"):
        init.update(media_id=request.GET["media_id"][:64], ctype="post", trigger="comment")
        if to_int(request.GET.get("account")) is not None:
            init["account"] = to_int(request.GET.get("account"))
    f = RuleForm(request.POST or None, request.FILES or None, instance=r, initial=init)
    if request.method == "POST" and f.is_valid():
        try:
            f.save()
        except ValidationError as e:
            f.add_error("voice", e)
        else:
            ct = ctype_of(f.instance.trigger)
            messages.success(request, f"کمپین {CTYPES[ct][0]} ذخیره شد")
            return redirect(f"/rules/?type={ct}&saved={f.instance.pk}")
    from automation.suggest import S as _S
    g = (r.follow_gate if r else {}) or {}
    init = {"suggest": _S, "gate": {"ask": g.get("ask", []), "again": g.get("again", []), "profile": g.get("profile", ""), "btn": g.get("i_followed", "")}}
    init["reminders"] = (r.reminders if r and r.reminders else _S["reminder"])
    if r:
        init.update(messages=r.messages, public=r.public_replies, buttons=r.buttons, flow=r.flow)
    if f.is_bound:  # server rejected the form: show what was typed, not suggestions
        cd = getattr(f, "cleaned_data", {})
        for k, key in (("messages", "messages_t"), ("public", "public_t"), ("buttons", "buttons_t"), ("flow", "flow_t")):
            if cd.get(key):
                init[k] = cd[key]
        if cd.get("reminder_t"):
            init["reminders"] = cd["reminder_t"]
    return render(request, "rule_form.html", {"nav_section": "campaigns" if r else "create", "f": f, "r": r, "b": Behavior.load(), "ig_ids": list(Account.objects.filter(kind="ig").values_list("id", flat=True)),
                                              "init": init, "tab": request.GET.get("type") or (ctype_of(r.trigger) if r else "direct")})


@login_required
def content_list(request, account_id):
    """Posts/stories of an IG account for the picker (id shown even when unpublished)."""
    acc = get_object_or_404(Account, pk=account_id, kind="ig")
    want = request.GET.get("kind", "post")
    try:
        rows = [x for x in zernio.content(acc.external_id) if x["kind"] in (("post", "reel") if want == "post" else (want,))]
    except Exception as e:
        return JsonResponse({"error": str(e)[:200], "rows": []})
    return JsonResponse({"rows": [{**x, "published": x.get("status", "published" if x.get("published", True) else "scheduled") == "published"} for x in rows]})


@login_required
@require_POST
def follow_test(request, account_id):
    """Real follow check for one person who has already messaged this account (Instagram only reveals it for them)."""
    acc = get_object_or_404(Account, pk=account_id, kind="ig")
    who = request.POST.get("who", "").strip().lstrip("@")
    c = Contact.objects.filter(account=acc).filter(Q(username__iexact=who) | Q(external_id=who)).first() if who else None
    if not c:
        return JsonResponse({"ok": False, "msg": "این شخص هنوز به این پیج پیام نداده است. اینستاگرام فقط برای کسانی که پیام داده‌اند فالو را نشان می‌دهد"})
    try:
        r = zernio.call("GET", f"/accounts/{acc.external_id}/relationships/{c.external_id}")
    except Exception as e:
        return JsonResponse({"ok": False, "msg": f"خطا: {e}"[:200]})
    f = r.get("isFollower")
    msg = "فالو کرده است ✓" if f is True else "فالو نکرده است" if f is False else "اینستاگرام وضعیت را نشان نمی‌دهد (" + str(r.get("unavailableReason") or "نامشخص") + ")"
    return JsonResponse({"ok": f is not None, "follows": f, "msg": msg})


@login_required
@require_POST
def rule_test(request, pk):
    """Send the campaign's first text to the operator: Telegram/WhatsApp go to the first known contact; Instagram needs a real conversation."""
    r = get_object_or_404(Rule, pk=pk)
    c = Contact.objects.filter(account=r.account, human=False, opted_out=False).exclude(conversation_id="", account__kind="ig").first()
    if not c:
        messages.error(request, "برای تست، باید حداقل یک نفر قبلاً به این اکانت پیام داده باشد")
        return redirect("rule_edit", pk=pk)
    from automation.handlers import _queue
    items = [{"action": "dm", "text": "[تست] " + engine.render(engine.variant(r.messages), c), "extra": {"buttons": r.buttons} if r.buttons else {}}]
    _queue(c, items, Behavior.load(), "dm", True)
    messages.success(request, f"پیام تست برای {c.label()} در صف ارسال قرار گرفت")
    return redirect("rule_edit", pk=pk)


@login_required
@require_POST
def rule_delete(request, pk):
    r = get_object_or_404(Rule, pk=pk)
    name, tp = r.name, next((k for k, c in CTYPES.items() if r.trigger in c[1]), "post")
    r.delete()
    messages.success(request, f"کمپین «{name}» حذف شد")
    return redirect(f"{reverse('rules')}?type={tp}")


# ---------- queue -----------------------------------------------------------
@login_required
def queue(request):
    rows = Outbound.objects.select_related("contact__account").filter(status__in=["pending", "held", "expired", "failed"]).order_by("status", "due_at")[:300]
    return render(request, "queue.html", {"rows": rows, "b": Behavior.load(), "now": timezone.now(), "f": BehaviorForm(instance=Behavior.load()),
                                          "resting": Account.objects.filter(rest_until__gt=timezone.now())})


@login_required
@require_POST
def queue_op(request, pk, op):
    o = get_object_or_404(Outbound, pk=pk)
    if op == "now":
        o.due_at, o.status = timezone.now(), "pending"
        o.save(update_fields=["due_at", "status"])
    elif op == "cancel":
        o.status = "cancelled"
        o.save(update_fields=["status"])
    elif op == "edit" and request.POST.get("text", "").strip():
        o.text = request.POST["text"].strip()
        o.save(update_fields=["text"])
    return redirect("queue")


# ---------- behaviour -------------------------------------------------------
# Zernio meters 10,000 outbound DMs/month per team (private replies included, comment replies free); without a card the next send fails
# with 403 message_allowance_exceeded. 10,000 / 30 days -> at most 330 a day, shared by all accounts of this panel.
DAILY_MAX = 330


class BehaviorForm(forms.ModelForm):
    def clean_daily_cap(self):
        n = self.cleaned_data["daily_cap"]
        if not 1 <= n <= DAILY_MAX:
            raise ValidationError(f"سقف روزانه باید بین ۱ تا {DAILY_MAX} باشد")
        return n

    class Meta:
        model = Behavior
        exclude = ["paused", "pause_until", "wa_daily_cap"]
        widgets = {"daily_cap": forms.NumberInput(attrs={"min": 1, "max": DAILY_MAX}),
                   "work_start": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
                   "work_end": forms.TimeInput(attrs={"type": "time"}, format="%H:%M")}

    def clean(self):
        d = super().clean()
        for lo, hi in [("delay_min_s", "delay_max_s"), ("gap_min_s", "gap_max_s"), ("rest_min_m", "rest_max_m"),
                       ("comment_delay_min_s", "comment_delay_max_s"), ("cps_min", "cps_max")]:
            if d.get(lo) is not None and d.get(hi) is not None and d[lo] > d[hi]:
                self.add_error(hi, "حداکثر باید بزرگ‌تر یا مساوی حداقل باشد")
        return d


@login_required
def behavior(request):
    b = Behavior.load()
    f = BehaviorForm(request.POST or None, instance=b)
    if request.method == "POST" and f.is_valid():
        f.save()
        messages.success(request, "رفتار انسانی ذخیره شد")
        return redirect("queue" if request.POST.get("next") == "queue" else "behavior")
    if request.POST.get("next") == "queue":
        rows = Outbound.objects.select_related("contact__account").filter(status__in=["pending", "held", "expired", "failed"]).order_by("status", "due_at")[:300]
        return render(request, "queue.html", {"rows": rows, "b": b, "now": timezone.now(), "f": f, "resting": Account.objects.filter(rest_until__gt=timezone.now())})
    return render(request, "behavior.html", {"f": f})


# ---------- accounts --------------------------------------------------------
@login_required
def accounts(request):
    if request.method == "GET":
        return redirect("/settings/?tab=connect")
    if request.method == "POST" and request.POST.get("tg_token"):
        acc = Account(kind="tg")
        try:
            telegram.connect(acc, request.POST["tg_token"].strip())
            messages.success(request, "ربات تلگرام متصل شد")
        except (ValidationError, ValueError) as e:
            messages.error(request, "; ".join(e.messages) if hasattr(e, "messages") else str(e))
        return redirect("/settings/?tab=connect")
    by = {k: list(Account.objects.filter(kind=k)) for k in LIMITS}
    return render(request, "accounts.html", {"by": by, "LIMITS": LIMITS,
                                             "wa": whatsapp.status()})


def _connect_page(request, ok, text, acc=None, status=200):
    return render(request, "connect_done.html", {"ok": ok, "text": text, "acc": acc}, status=status)


@login_required
def connect(request, platform):
    """Opens in its own browser tab. A one-time token in the callback path ties the return to this session."""
    if platform != "instagram":
        return redirect("/settings/?tab=connect")
    re_pk = request.GET.get("re", "")
    again = Account.objects.filter(kind="ig", pk=re_pk).exists() if re_pk.isdigit() else False
    if not again and Account.objects.filter(kind="ig").count() >= LIMITS["ig"]:
        return _connect_page(request, False, f"حداکثر {LIMITS['ig']} اکانت اینستاگرام مجاز است")
    tok = uuid.uuid4().hex
    request.session["ig_connect"] = (request.session.get("ig_connect", []) + [tok])[-5:]
    try:
        url = zernio.connect_url("instagram", f"{settings.PUBLIC_URL}/accounts/callback/{tok}/")
    except Exception as e:  # noqa: BLE001
        return _connect_page(request, False, "سرویس اتصال اینستاگرام هنوز پیکربندی نشده است؛ با پشتیبانی تماس بگیرید" if getattr(e, "code", "") == "no_key" else "اتصال به اینستاگرام ممکن نشد؛ چند لحظه بعد دوباره تلاش کنید")
    return redirect(url)


@login_required
def connect_callback(request, token=""):
    g = request.GET
    toks = request.session.get("ig_connect", [])
    if not token or token not in toks:
        return _connect_page(request, False, "این لینک اتصال معتبر نیست یا منقضی شده؛ از تنظیمات دوباره شروع کنید", status=403)
    request.session["ig_connect"] = [t for t in toks if t != token]
    request.session.modified = True
    if g.get("error"):
        return _connect_page(request, False, "اتصال از سمت اینستاگرام لغو یا رد شد؛ دوباره تلاش کنید")
    ext = g.get("accountId", "")
    if not ext:
        return _connect_page(request, False, "پاسخی از اینستاگرام نیامد؛ دوباره تلاش کنید")
    try:  # never trust the query string: the account must really exist in our Zernio profile and be live
        info = next((a for a in zernio.accounts() if a.get("id") == ext), None)
    except Exception:  # noqa: BLE001
        return _connect_page(request, False, "اتصال انجام شد ولی بررسی آن ممکن نشد؛ صفحهٔ تنظیمات را تازه کنید")
    prof = Setting.get("zernio_profile")
    if not info or info.get("platform") != "instagram" or (prof and info.get("profileId") not in (prof, None)):
        return _connect_page(request, False, "این اکانت در پروفایل شما پیدا نشد", status=403)
    user = info.get("username") or g.get("username", "")
    pic = info.get("profilePicture") or g.get("profilePicture") or ""
    pic = pic[:500] if pic.startswith("https://") else ""
    try:  # the picture is decoration: a URL the validator dislikes must never block the connection
        URLValidator()(pic)
    except ValidationError:
        pic = ""
    acc = Account.objects.filter(kind="ig", external_id=ext).first() or (Account.objects.filter(kind="ig", username=user).first() if user else None)
    try:
        if acc:  # reconnect: same page (even if Zernio issued a new id) keeps its campaigns, history and settings
            acc.external_id, acc.active = ext, True
            acc.username, acc.avatar = user or acc.username, pic or acc.avatar
            acc.full_clean()
            acc.save()
        else:
            acc = Account(kind="ig", external_id=ext, username=user, avatar=pic)
            acc.full_clean()
            acc.save()
    except ValidationError as e:  # limit reached: undo only what THIS attempt created
        if not Account.objects.filter(kind="ig", external_id=ext).exists():
            try:
                zernio.disconnect(ext)
            except Exception:  # noqa: BLE001
                pass
        return _connect_page(request, False, "؛ ".join(e.messages))
    from django.core.cache import cache
    cache.delete("zernio_conn")
    return _connect_page(request, True, f"اینستاگرام {acc.username} متصل شد", acc)


@login_required
def connect_status(request):
    """Polled by the settings page that is waiting for the new tab to finish."""
    return JsonResponse({"ig": list(Account.objects.filter(kind="ig", active=True).values_list("pk", flat=True))})


@login_required
def conn_status(request):
    from core.context import conn_state
    return JsonResponse({"c": {k: ok for k, _, ok, _ in conn_state(live=True)}})


@login_required
def wa_status(request):
    st = whatsapp.status()
    if st.get("status") == "open" and st.get("me"):
        jid = st["me"]
        num = jid.split("@")[0].split(":")[0]
        if not Account.objects.filter(kind="wa").exists():
            Account.objects.create(kind="wa", external_id=jid, username=num)
        Account.objects.filter(kind="wa").update(active=True, external_id=jid, username=num)   # a re-paired phone number replaces the old label
    elif st.get("status") == "qr":
        Account.objects.filter(kind="wa", active=True).update(active=False)
    if st.get("status") == "qr":
        try:
            st["qr"] = whatsapp.qr()
        except Exception:
            st["qr"] = None
    return render(request, "_wa.html", {"wa": st, "by": {"wa": Account.objects.filter(kind="wa")}})


@login_required
@require_POST
def account_remove(request, pk):
    acc = get_object_or_404(Account, pk=pk)
    try:
        if acc.kind == "wa":
            whatsapp.logout()
        elif acc.kind == "ig":
            zernio.disconnect(acc.external_id)
    except Exception:
        pass
    acc.delete()
    messages.success(request, "اکانت جدا شد")
    return redirect("/settings/?tab=connect")


# ---------- posts -----------------------------------------------------------
MAGIC = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png"}


def _kind(head):
    for m, ext in MAGIC.items():
        if head.startswith(m):
            return ext
    if head[4:8] == b"ftyp":
        return "mp4"
    return None


PTABS = [("post", "پست"), ("story", "استوری"), ("trial", "ترایل")]
FEED = ("post", "carousel", "reel")


def _ptab(t):
    return t if t in dict(PTABS) else "post"


def _plist(tab):
    q = ScheduledPost.objects.prefetch_related("accounts")
    return {"post": q.filter(type__in=FEED, trial=False), "story": q.filter(type="story"), "trial": q.filter(trial=True)}[tab]


class PostForm(forms.Form):
    accounts = forms.ModelMultipleChoiceField(queryset=Account.objects.filter(kind="ig"), label="اکانت‌ها",
                                              widget=forms.CheckboxSelectMultiple)
    type = forms.ChoiceField(choices=[c for c in ScheduledPost.TYPES], label="نوع")
    caption = forms.CharField(required=False, max_length=2200, widget=forms.Textarea(attrs={"rows": 5, "placeholder": "کپشن…"}), label="کپشن")
    due_at = forms.DateTimeField(label="زمان انتشار", widget=forms.HiddenInput,
                                 input_formats=["%Y-%m-%dT%H:%M"])
    graduation = forms.ChoiceField(required=False, label="ارتقای ریلز آزمایشی",
                                   choices=[("SS_PERFORMANCE", "خودکار، اگر عملکرد خوبی داشت"), ("MANUAL", "دستی، از داخل اپ اینستاگرام")])

    def clean_due_at(self):
        d = self.cleaned_data["due_at"]
        now = timezone.now().replace(second=0, microsecond=0)  # the picker has minute resolution
        if d < now + timedelta(minutes=service.MIN_AHEAD_MIN):
            raise ValidationError("زمان انتشار باید حداقل ۱ ساعت بعد باشد")
        if d > timezone.now() + timedelta(hours=service.MAX_AHEAD_H):
            raise ValidationError(f"حداکثر {service.MAX_AHEAD_H} ساعت (۳ روز) آینده قابل زمان‌بندی است")
        return d

    def clean_caption(self):
        c = self.cleaned_data.get("caption", "")
        if len(re.findall(r"#[\w\u0600-\u06FF\u200c]+", c)) > 30:
            raise ValidationError("اینستاگرام بیشتر از ۳۰ هشتگ در یک کپشن را نمی‌پذیرد")
        return c


@login_required
def posts(request):
    tab = _ptab(request.GET.get("type"))
    counts = {k: _plist(k).count() for k, _ in PTABS}
    return render(request, "posts.html", {"posts": _plist(tab), "tab": tab, "section": tab, "ptabs": [(k, l, counts[k]) for k, l in PTABS]})


MB = 1024 * 1024
# Instagram limits (docs.zernio.com/platforms/instagram): image 8 MB; video 300 MB (reel, carousel) / 100 MB (story);
# duration: reel 15 min, carousel video ~90 s, story 60 s. Trial reels are reels.
IMG_MAX = 8 * MB
VID_MAX = {"post": 0, "carousel": 300 * MB, "reel": 300 * MB, "story": 100 * MB}
VID_SEC = {"carousel": 90.5, "reel": 900.5, "story": 60.5}


def _save_media(files, t="post"):
    heads = []
    for up in files:
        ext = _kind(up.read(12))
        up.seek(0)
        if not ext:
            raise ValidationError("فقط jpg، png یا mp4")
        cap = IMG_MAX if ext != "mp4" else VID_MAX.get(t, 0)
        if ext == "mp4" and not cap:
            continue  # a single post is a photo; _check_files names the problem
        if up.size > cap:
            raise ValidationError(f"حداکثر حجم {'عکس ۸ مگابایت' if ext != 'mp4' else 'ویدیو ' + str(cap // MB).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')) + ' مگابایت'} است")
        heads.append(ext)
    paths = []
    try:
        for up in files:
            ext = _kind(up.read(12))
            up.seek(0)
            name = f"{uuid.uuid4().hex}.{ext}"
            with open(f"{settings.MEDIA_ROOT}/{name}", "wb") as out:
                for ch in up.chunks():
                    out.write(ch)
            paths.append(f"/media/{name}")
            if ext == "mp4" and t in VID_SEC:
                sec = voice.duration(f"{settings.MEDIA_ROOT}/{name}")
                if sec is not None and sec > VID_SEC[t]:
                    lim = {"story": "۶۰ ثانیه", "carousel": "۹۰ ثانیه", "reel": "۱۵ دقیقه"}[t]
                    raise ValidationError(f"مدت ویدیو حداکثر {lim} است")
    except Exception:
        for p in paths:
            try:
                os.remove(f"{settings.MEDIA_ROOT}/{os.path.basename(p)}")
            except OSError:
                pass
        raise
    return paths


def _check_files(t, paths):
    n = len(paths)
    if t == "carousel" and not 2 <= n <= 20:
        raise ValidationError("اسلاید ۲ تا ۲۰ فایل می‌خواهد")
    if t != "carousel" and n != 1:
        raise ValidationError("این نوع دقیقاً ۱ فایل می‌خواهد")
    if t == "reel" and not paths[0].endswith(".mp4"):
        raise ValidationError("ریلز فقط ویدیوی mp4 است")
    if t in ("post", "carousel") and any(p.endswith(".mp4") for p in paths) and t == "post":
        raise ValidationError("پست تکی عکس است. برای ویدیو «ریلز» را انتخاب کنید")


def _zbody(sp):
    """The Zernio request body for a ScheduledPost (used on create and on studio edits)."""
    opts = {"contentType": "story"} if sp.type == "story" else {}
    if sp.trial:
        opts["trialParams"] = {"graduationStrategy": sp.graduation or "SS_PERFORMANCE"}
    if sp.type == "reel":
        if sp.cover:
            opts["instagramThumbnail"] = settings.PUBLIC_URL + sp.cover
        elif sp.thumb_ms:
            opts["thumbOffset"] = sp.thumb_ms
    return {"content": sp.caption,
            "mediaItems": [{"type": "video" if p.endswith(".mp4") else "image", "url": settings.PUBLIC_URL + p} for p in sp.media],
            "platforms": [{"platform": "instagram", "accountId": a.external_id, **({"platformSpecificData": opts} if opts else {})} for a in sp.accounts.all()],
            "scheduledFor": sp.due_at.isoformat(), "timezone": "Asia/Tehran"}


KINDS = {"post": ("post", "post"), "carousel": ("post", "carousel"), "reel": ("post", "reel"), "story": ("story", "story"), "trial": ("trial", "reel")}


@login_required
def post_new(request):
    kind = request.POST.get("kind") or request.GET.get("kind")
    tab = _ptab(request.POST.get("ctab") or request.GET.get("type"))
    if kind in KINDS:
        tab = KINDS[kind][0]
    init = {"type": {"story": "story", "trial": "reel"}.get(tab, "post"), "graduation": "SS_PERFORMANCE"}
    if kind in KINDS:
        init["type"] = KINDS[kind][1]
    f = PostForm(request.POST or None, initial=init)
    if request.method == "POST":
        if kind in KINDS:
            f.data = f.data.copy(); f.data["type"] = KINDS[kind][1]
        elif tab == "story":
            f.data = f.data.copy(); f.data["type"] = "story"
        elif tab == "trial":
            f.data = f.data.copy(); f.data["type"] = "reel"
        if f.is_valid():
            t, paths = f.cleaned_data["type"], []
            try:
                paths = _save_media(request.FILES.getlist("media"), t)
                _check_files(t, paths)
            except ValidationError as e:
                for p in paths:
                    try:
                        os.remove(f"{settings.MEDIA_ROOT}/{os.path.basename(p)}")
                    except OSError:
                        pass
                f.add_error(None, e)
            else:
                cover = ""
                if t == "reel" and request.FILES.get("cover"):
                    try:
                        up = request.FILES["cover"]
                        if _kind(up.read(12)) not in ("jpg", "png") or up.size > IMG_MAX:
                            raise ValidationError("کاور باید jpg یا png و حداکثر ۸ مگابایت باشد")
                        up.seek(0)
                        cover = _save_media([up], "post")[0]
                    except ValidationError as e:
                        for p in paths:
                            os.remove(f"{settings.MEDIA_ROOT}/{os.path.basename(p)}")
                        f.add_error(None, e)
                        paths = None
            if paths is not None and not f.errors:
                sp = ScheduledPost.objects.create(cover=cover, thumb_ms=0 if cover else max(0, min(to_int(request.POST.get("thumb_s"), 0), 900)) * 1000,type=t, caption=f.cleaned_data["caption"], media=paths, due_at=f.cleaned_data["due_at"],
                                                  trial=(tab == "trial"), graduation=f.cleaned_data["graduation"] if tab == "trial" else "")
                sp.accounts.set(f.cleaned_data["accounts"])
                try:
                    body = _zbody(sp)
                    r = zernio.create_post(f"post:{sp.id}", **body)
                    sp.zernio_post_id = (r.get("data") or r.get("post") or r).get("id", "")
                    sp.save(update_fields=["zernio_post_id"])
                    messages.success(request, "زمان‌بندی شد")
                except Exception as e:
                    service.finish(sp, "failed", str(e))
                    messages.error(request, "ارسال به اینستاگرام ناموفق بود؛ جزئیات در فهرست زمان‌بندی")
                return redirect(f"/posts/?type={tab}")
    now_l = timezone.localtime().replace(second=0, microsecond=0)
    k0 = kind if kind in KINDS else ("story" if tab == "story" else "trial" if tab == "trial" else (f["type"].value() if f["type"].value() in ("carousel", "reel") else "post"))
    days = [(now_l + timedelta(days=i)) for i in range(4)]
    return render(request, "post_new.html", {"f": f, "tab": tab, "ahead": service.MAX_AHEAD_H, "section": "schedule",
                                             "ptabs": [(k, l, _plist(k).count()) for k, l in PTABS], "now_l": now_l.strftime("%Y-%m-%dT%H:%M"), "kind0": k0, "days": days,
                                             "kinds": [("post", "پست"), ("carousel", "اسلاید"), ("reel", "ریلز"), ("story", "استوری"), ("trial", "ریلز ترایل")],
                                             "init_due": (f["due_at"].value() or "") if request.method == "POST" else "",
                                             "tabs": [("post", "پست"), ("story", "استوری"), ("trial", "ترایل")]})


# ---------- schedule list: edit caption/cover of items that are not published yet ----------
def _tab_of(sp):
    return "trial" if sp.trial else "story" if sp.type == "story" else "post"


STUDIO_TABS = [("editor", "ادیتور ویدیو", "/studio/"), ("images", "عکس‌ساز", "/studio/images/"), ("videos", "ویدیوساز", "/studio/videos/")]


def _studio(request, tpl, section):
    from core import studio_ai
    caps = studio_ai.caps()
    on = {"editor": caps["edit"], "images": caps["image"], "videos": caps["video"]}[section]
    return render(request, tpl, {"stabs": STUDIO_TABS, "section": section, "connected": on, "ai_edit": caps["edit"]})


def _ai_json(request):
    import json as _j
    if request.method != "POST":
        return None, JsonResponse({"error": "POST"}, status=405)
    if len(request.body) > 20000:
        return None, JsonResponse({"error": "درخواست بیش از حد بزرگ است"}, status=413)
    try:
        d = _j.loads(request.body)
        return (d if isinstance(d, dict) else {}), None
    except ValueError:
        return None, JsonResponse({"error": "درخواست نامعتبر"}, status=400)


@login_required
def studio_ai_edit(request):
    from core import studio_ai
    d, err = _ai_json(request)
    if err:
        return err
    prompt = str(d.get("prompt") or "").replace("\x00", "").strip()[:1000]
    clips = [x for x in (d.get("clips") or [])[:30] if isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x <= 600]
    if not prompt or not clips:
        return JsonResponse({"error": "اول ویدیو را باز کنید و درخواست را بنویسید"}, status=400)
    try:
        if not studio_ai.caps()["edit"]:
            raise studio_ai.NotReady("مدل استودیو متصل نیست")
        studio_ai.spend("edit")
        return JsonResponse(studio_ai.edit(prompt, clips))
    except studio_ai.NotReady as e:
        return JsonResponse({"error": str(e)}, status=429 if "سقف" in str(e) else 503)
    except Exception:  # noqa: BLE001 - gateway down / bad answer: never a 500 page
        return JsonResponse({"error": "مدل پاسخ نداد؛ چند لحظه بعد دوباره امتحان کنید"}, status=502)


@login_required
def studio_ai_image(request):
    from core import studio_ai
    d, err = _ai_json(request)
    if err:
        return err
    prompt = str(d.get("prompt") or "").replace("\x00", "").strip()[:1000]
    size = {"1:1": "1024x1024", "4:5": "1024x1280", "9:16": "1024x1792"}.get(d.get("ar"), "1024x1024")
    if not prompt:
        return JsonResponse({"error": "توضیح را بنویسید"}, status=400)
    try:
        studio_ai.spend("image")
        return JsonResponse({"src": studio_ai.image(prompt, size)})
    except studio_ai.NotReady as e:
        return JsonResponse({"error": str(e)}, status=503)
    except Exception:  # noqa: BLE001
        return JsonResponse({"error": "ساخت عکس ناموفق بود؛ دوباره امتحان کنید"}, status=502)


@login_required
def studio(request):
    return _studio(request, "studio.html", "editor")


@login_required
def studio_images(request):
    return _studio(request, "studio_images.html", "images")


@login_required
def studio_videos(request):
    return _studio(request, "studio_videos.html", "videos")


@login_required
def post_edit(request, pk):
    sp = get_object_or_404(ScheduledPost, pk=pk, status="scheduled")
    err = ""
    now = timezone.now()
    if request.method == "POST":
        cap = request.POST.get("caption", "")
        old = (sp.caption, sp.cover, sp.thumb_ms, sp.due_at)
        new_cover = ""
        try:
            if len(cap) > 2200:
                raise ValidationError("کپشن حداکثر ۲٬۲۰۰ حرف است")
            if len(re.findall(r"#[\w\u0600-\u06FF\u200c]+", cap)) > 30:
                raise ValidationError("اینستاگرام بیشتر از ۳۰ هشتگ در یک کپشن را نمی‌پذیرد")
            if sp.due_at < now + timedelta(minutes=2):
                raise ValidationError("زمان انتشار نزدیک است و دیگر قابل ویرایش نیست")
            try:
                due = timezone.make_aware(datetime.strptime(request.POST.get("due_at", ""), "%Y-%m-%dT%H:%M"))
            except ValueError:
                raise ValidationError("زمان انتشار نامعتبر است")
            if due != sp.due_at.replace(second=0, microsecond=0):  # a changed time must respect the 1 h .. 72 h window
                if due < now.replace(second=0, microsecond=0) + timedelta(minutes=service.MIN_AHEAD_MIN):
                    raise ValidationError("زمان انتشار باید حداقل ۱ ساعت بعد باشد")
                if due > now + timedelta(hours=service.MAX_AHEAD_H):
                    raise ValidationError(f"حداکثر {service.MAX_AHEAD_H} ساعت (۳ روز) آینده قابل زمان‌بندی است")
                sp.due_at = due
            if sp.type == "reel" and request.FILES.get("cover"):
                up = request.FILES["cover"]
                if _kind(up.read(12)) not in ("jpg", "png") or up.size > IMG_MAX:
                    raise ValidationError("کاور باید jpg یا png و حداکثر ۸ مگابایت باشد")
                up.seek(0)
                new_cover = _save_media([up], "post")[0]
            sp.caption = cap
            if sp.type == "reel":
                if new_cover:
                    sp.cover, sp.thumb_ms = new_cover, 0
                elif request.POST.get("thumb_s") not in (None, ""):
                    sp.cover, sp.thumb_ms = "", max(0, min(to_int(request.POST.get("thumb_s"), 0), 900)) * 1000
            try:
                if sp.zernio_post_id:
                    zernio.update_post(sp.zernio_post_id, **_zbody(sp))
            except Exception as e:
                raise ValidationError("به‌روزرسانی در اینستاگرام ناموفق بود؛ دوباره تلاش کنید")
            if new_cover and old[1]:
                try:
                    os.remove(f"{settings.MEDIA_ROOT}/{os.path.basename(old[1])}")
                except OSError:
                    pass
            sp.save(update_fields=["caption", "cover", "thumb_ms", "due_at"])
            messages.success(request, "ذخیره شد")
            return redirect(f"/posts/?type={_tab_of(sp)}")
        except (ValidationError, ValueError) as e:
            if new_cover:
                try:
                    os.remove(f"{settings.MEDIA_ROOT}/{os.path.basename(new_cover)}")
                except OSError:
                    pass
            sp.caption, sp.cover, sp.thumb_ms, sp.due_at = old
            err = e.messages[0] if hasattr(e, "messages") else "مقدار نامعتبر"
    now_l = timezone.localtime().replace(second=0, microsecond=0)
    due_val = request.POST.get("due_at") or timezone.localtime(sp.due_at).strftime("%Y-%m-%dT%H:%M")
    return render(request, "post_edit.html", {"sp": sp, "err": err, "cap": request.POST.get("caption", sp.caption), "thumb_s": sp.thumb_ms // 1000,
                                              "can_cover": sp.type == "reel", "back": f"/posts/?type={_tab_of(sp)}", "days": [now_l + timedelta(days=i) for i in range(4)],
                                              "now_l": now_l.strftime("%Y-%m-%dT%H:%M"), "due_val": due_val, "orig_due": timezone.localtime(sp.due_at).strftime("%Y-%m-%dT%H:%M"),
                                              "ahead": service.MAX_AHEAD_H})


@login_required
@require_POST
def post_delete(request, pk):
    sp = get_object_or_404(ScheduledPost, pk=pk)
    if sp.zernio_post_id and sp.status == "scheduled":
        try:
            zernio.delete_post(sp.zernio_post_id)
        except Exception:
            pass
    service.remove_files(sp)
    sp.delete()
    return redirect(request.POST.get("next") or "posts")


# ---------- WhatsApp / Telegram template builder (separate from Instagram campaigns) ----------
CHAN_KIND = {"wa": "whatsapp", "tg": "telegram"}
CHAN_FA = {"wa": "واتس‌اپ", "tg": "تلگرام"}
TPL_TRIGGERS = [("dm", "پیام شامل کلمهٔ کلیدی"), ("welcome", "اولین پیام هر مخاطب"), ("default", "هر پیامی که قالب دیگری نخورد")]


class ChannelTemplateForm(forms.Form):
    """WhatsApp/Telegram template. The page script fills the hidden fields; every value is re-validated here."""
    name = forms.CharField(label="نام قالب", max_length=80, error_messages={"required": "نام قالب را بنویسید"})
    trigger = forms.ChoiceField(label="چه زمانی ارسال شود؟", choices=TPL_TRIGGERS, widget=forms.RadioSelect, initial="dm")
    keywords_t = forms.CharField(label="کلمات کلیدی", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    messages_t = forms.CharField(required=False, widget=forms.HiddenInput)
    buttons_j = forms.CharField(required=False, widget=forms.HiddenInput)
    instant = forms.BooleanField(label="فوری (بدون تأخیر انسانی)", required=False)
    active = forms.BooleanField(label="فعال", required=False, initial=True)
    MAX_OPT = 6

    def __init__(self, *a, kind="wa", **kw):
        super().__init__(*a, **kw)
        self.kind = kind

    def clean_messages_t(self):
        """Up to 5 messages sent one after another (stored as one text joined by ---, which the sender splits)."""
        parts = [m.strip() for m in self.cleaned_data["messages_t"].replace("\r", "").replace("\x00", "").split("\n---\n") if m.strip()]
        if not parts:
            raise ValidationError("متن پاسخ را بنویسید")
        if len(parts) > 5:
            raise ValidationError("حداکثر ۵ پیام پشت‌سرهم")
        cap = 4000 if self.kind == "tg" else 3000
        if any(len(x) > cap for x in parts):
            raise ValidationError(f"هر پیام حداکثر {cap} حرف است")
        return ["\n---\n".join(parts)]

    def clean_buttons_j(self):
        """[{title, url?, reply?}] -> (buttons, flow). An option without a link may carry its own reply (sent when it is tapped / its number is sent)."""
        import json as _j
        try:
            raw = _j.loads(self.cleaned_data["buttons_j"] or "[]")
        except ValueError:
            raise ValidationError("گزینه‌ها نامعتبرند")
        if self.kind != "tg":   # personal WhatsApp shows no buttons: WhatsApp templates are text only
            return [], {}
        if not isinstance(raw, list) or len(raw) > self.MAX_OPT:
            raise ValidationError(f"حداکثر {self.MAX_OPT} گزینه")
        btns, flow, seen = [], {}, set()
        for x in raw:
            if not isinstance(x, dict):
                continue
            t = str(x.get("title") or "").replace("\x00", "").replace("\n", " ").strip()[:30]
            u = str(x.get("url") or "").strip()[:500]
            rep = str(x.get("reply") or "").replace("\x00", "").replace("\r", "").strip()[:1000]
            if not t:
                continue
            if engine.norm(t) in seen:
                raise ValidationError(f"عنوان «{t}» تکراری است")
            seen.add(engine.norm(t))
            if u:
                try:
                    URLValidator(schemes=["http", "https"])(u)
                except ValidationError:
                    raise ValidationError(f"لینک «{t}» باید با http یا https شروع شود")
                btns.append({"title": t, "url": u})
            else:
                btns.append({"title": t, "payload": t})
                if rep:
                    flow[t] = {"text": rep, "buttons": []}
        return btns, flow

    def clean(self):
        d = super().clean()
        if d.get("trigger") == "dm" and not _lines(d.get("keywords_t")):
            self.add_error("keywords_t", "برای این حالت حداقل یک کلمهٔ کلیدی لازم است")
        return d


def _tpl_page(request, kind, pk=None):
    acc = Account.objects.filter(kind=kind).order_by("id").first()
    r = get_object_or_404(Rule, pk=pk, account__kind=kind) if pk else None
    base = f"/{CHAN_KIND[kind]}/"
    init = {}
    if r:
        init = {"name": r.name, "trigger": r.trigger if r.trigger in dict(TPL_TRIGGERS) else "dm", "keywords_t": "\n".join(r.keywords), "instant": r.instant, "active": r.active}
    f = ChannelTemplateForm(request.POST or None, kind=kind, initial=init)
    if request.method == "POST":
        if request.POST.get("act") == "delete" and r:
            r.delete()
            messages.success(request, "قالب حذف شد")
            return redirect(f"{base}?tab=reply")
        if not acc and not r:
            messages.error(request, f"اول {CHAN_FA[kind]} را در تنظیمات ← اتصال‌ها وصل کنید")
        elif f.is_valid():
            d = f.cleaned_data
            r = r or Rule(account=acc)
            r.name, r.trigger, r.keywords = d["name"], d["trigger"], _lines(d["keywords_t"]) if d["trigger"] == "dm" else []
            r.messages, (r.buttons, r.flow), r.instant, r.active = d["messages_t"], d["buttons_j"], d["instant"], d["active"]
            r.match, r.repeat, r.exclude, r.media_id, r.public_replies, r.require_follow, r.follow_gate = "contains", "once", [], "", [], False, {}
            r.save()
            messages.success(request, "قالب ذخیره شد")
            return redirect(f"{base}?tab=reply&saved={r.pk}")
    # what the builder starts with: the posted values after a rejected save, else the saved template
    if f.is_bound:
        msgs = request.POST.get("messages_t", "").replace("\r", "").split("\n---\n") or [""]
        try:
            import json as _j
            opts = _j.loads(request.POST.get("buttons_j") or "[]")
        except ValueError:
            opts = []
    elif r:
        msgs = (r.messages[0] if r.messages else "").split("\n---\n")
        opts = [{"title": b["title"], "url": b.get("url", ""), "reply": (r.flow or {}).get(b["title"], {}).get("text", "")} for b in r.buttons]
    else:
        msgs, opts = [""], []
    return render(request, "channel_template.html", {"f": f, "r": r, "kind": kind, "label": CHAN_FA[kind], "base": base, "acc": acc,
                                                      "data": {"kind": kind, "msgs": msgs, "opts": opts if isinstance(opts, list) else [],
                                                               "page": (acc.username if acc else "") or CHAN_FA[kind]}})


@login_required
@never_cache
def wa_template(request, pk=None):
    return _tpl_page(request, "wa", pk)


@login_required
@never_cache
def tg_template(request, pk=None):
    return _tpl_page(request, "tg", pk)


# ---------- sections: telegram / whatsapp / analytics / settings -----------
from django.contrib.auth.models import User
from automation import ai


def _mode_ctx(kind):
    from core import llm
    return {"mode": Setting.get(f"mode_{kind}", "template"), "ai_prompt": Setting.get(f"ai_{kind}_prompt", ai.DEFAULT_PROMPT), "ai_ready": llm.ready()}


def _channel(request, kind, tpl):
    tab = request.GET.get("tab", "reply")
    if request.method == "POST" and request.POST.get("save") == "mode":
        mode = "ai" if request.POST.get("mode") == "ai" else "template"
        prompt = request.POST.get("prompt", "").replace("\x00", "").strip()[:4000]
        if mode == "ai" and not prompt:
            messages.error(request, "برای پاسخ هوش مصنوعی دستورالعمل را بنویسید")
            return redirect(f"{request.path}?tab=reply")
        Setting.put(f"mode_{kind}", mode)
        if prompt:
            Setting.put(f"ai_{kind}_prompt", prompt)
        messages.success(request, "نحوهٔ پاسخ‌گویی ذخیره شد")
        return redirect(f"{request.path}?tab=reply")
    ctx = {"tab": tab, "rules": Rule.objects.filter(account__kind=kind).select_related("account"), "accs": Account.objects.filter(kind=kind),
           "saved": to_int(request.GET.get("saved"), 0), "tpl_base": f"/{CHAN_KIND[kind]}/templates/",
           **_mode_ctx(kind)}
    return ctx


@login_required
def telegram_page(request):
    if request.method == "POST" and request.POST.get("tg_token"):
        return accounts(request)
    if request.method == "GET" and request.GET.get("tab", "chats") != "reply":
        from inbox import views as ibx
        return ibx.page(request, wa_page="tg")
    ctx = _channel(request, "tg", "telegram.html")
    if not isinstance(ctx, dict):
        return ctx
    return render(request, "telegram.html", ctx)


@login_required
def whatsapp_page(request):
    if request.method == "GET" and request.GET.get("tab", "chats") != "reply":
        from inbox import views as ibx
        return ibx.page(request, wa_page=True)
    ctx = _channel(request, "wa", "whatsapp.html")
    if not isinstance(ctx, dict):
        return ctx
    from inbox.views import unread_counts
    ctx["p_total"] = {"wa": unread_counts().get(("wa", "dm"), 0)}
    ctx.update(wa=whatsapp.status(), by_wa={"wa": ctx["accs"]})
    return render(request, "whatsapp.html", ctx)


@login_required
@require_POST
def wa_reconnect(request):
    try:
        whatsapp.reconnect()
        messages.success(request, "اتصال مجدد شروع شد. کد QR جدید چند ثانیه دیگر نمایش داده می‌شود")
    except Exception:
        messages.error(request, "سرویس واتس‌اپ در دسترس نیست")
    return redirect(request.POST.get("next") or "settings")


def _camp_export(request):
    from core import portable
    ids = [int(x) for x in request.POST.getlist("ids") if x.isdigit()]
    qs = Rule.objects.select_related("account").order_by("id")
    qs = qs.filter(pk__in=ids) if ids else qs
    data = portable.export(list(qs))
    if not data["campaigns"]:
        messages.error(request, "کمپینی برای خروجی گرفتن نیست")
        return redirect("/settings/?tab=general")
    import json
    r = HttpResponse(json.dumps(data, ensure_ascii=False, indent=1), content_type="application/json; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="campaigns-{timezone.localdate():%Y%m%d}.json"'
    r["Cache-Control"] = "no-store"
    return r


def _camp_import(request):
    from core import portable
    import json
    f = request.FILES.get("file")
    if not f:
        return messages.error(request, "فایلی انتخاب نشده است")
    if f.size > portable.MAX_BYTES:
        return messages.error(request, "فایل بزرگ‌تر از حد مجاز است")
    try:
        data = json.loads(f.read().decode("utf-8-sig"))
        res = portable.import_rules(data, active=bool(request.POST.get("activate")))
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        return messages.error(request, str(e) if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError) else "فایل خوانا نیست یا JSON معتبر نیست")
    if res["added"]:
        messages.success(request, f"{portable.fa(res['added'])} کمپین اضافه شد" + ("" if request.POST.get("activate") else "؛ همه خاموش‌اند تا خودتان فعالشان کنید"))
    else:
        messages.warning(request, "هیچ کمپینی اضافه نشد")
    for n in res["notes"][:10]:
        messages.warning(request, n)
    for name, why in res["skipped"][:10]:
        messages.warning(request, f"«{name}» اضافه نشد: {why}")
    if len(res["skipped"]) > 10:
        messages.warning(request, f"و {portable.fa(len(res['skipped']) - 10)} مورد دیگر هم اضافه نشد")


def _upd_act(request):
    """The only update action in the panel: fetch from GitHub and install the newest signed release of the official repo (superuser only; deploy/update.py verifies signature + SHA-256)."""
    from core import updater
    if not updater.available():
        return messages.error(request, "به‌روزرسان روی سرور نصب نیست")
    cur = updater.state()
    if cur.get("phase") in ("fetching", "checking", "backup", "building", "restarting", "verifying", "rollback"):
        return messages.error(request, "یک عملیات در حال انجام است؛ صبر کنید تمام شود")
    updater.request("apply")
    messages.success(request, "به‌روزرسانی شروع شد")


def _version():
    try:
        return (settings.BASE_DIR / "VERSION").read_text()[:40].strip()
    except OSError:
        return ""


@login_required
def update_state(request):
    from core import updater
    if not request.user.is_superuser:
        return JsonResponse({"error": "forbidden"}, status=403)
    st = updater.state()
    st.pop("log", None) if request.GET.get("nolog") else None
    return JsonResponse({"ok": updater.available(), **{k: st.get(k) for k in ("phase", "msg", "ok", "log", "remote", "installed", "available", "updated", "checked_at")}})


@login_required
def settings_page(request):
    tab = request.GET.get("tab", "general")
    if tab in ("admins", "update") and not request.user.is_superuser:
        return redirect("/settings/?tab=general")
    if request.method == "POST":
        act = request.POST.get("act")
        if act == "camp_export":
            return _camp_export(request)
        if act == "camp_import":
            _camp_import(request)
        elif act == "upd_apply" and not request.user.is_superuser:
            messages.error(request, "این بخش برای شما در دسترس نیست")
        elif act == "upd_apply":
            _upd_act(request)
        elif act == "calendar" and request.POST.get("calendar") in ("jalali", "gregorian"):
            Setting.put("calendar", request.POST["calendar"])
            messages.success(request, "تقویم ذخیره شد")
        elif act in ("admin_add", "admin_del") and not request.user.is_superuser:
            messages.error(request, "این بخش برای شما در دسترس نیست")
        elif act == "admin_add":
            from core.setup import USERNAME_RE, password_problems
            u, pw = request.POST.get("username", "").strip(), request.POST.get("password", "")
            if not USERNAME_RE.match(u) or User.objects.filter(username=u).exists():
                messages.error(request, "نام کاربری نامعتبر یا تکراری است")
            elif password_problems(pw):
                messages.error(request, "رمز: " + "، ".join(password_problems(pw)))
            else:
                User.objects.create_user(u, password=pw, is_staff=False, is_superuser=False)
                messages.success(request, "ادمین اضافه شد")
        elif act == "admin_del":
            if User.objects.count() > 1 and str(request.user.pk) != request.POST.get("pk"):
                User.objects.filter(pk=request.POST.get("pk")).delete()
                messages.success(request, "ادمین حذف شد")
            else:
                messages.error(request, "حذف ممکن نیست (خودتان یا آخرین ادمین)")
        elif act == "news_sources":
            from insights import news as _n
            lines = [x.strip() for x in request.POST.get("sources", "").splitlines() if x.strip()]
            bad = [x for x in lines if not _n.safe_url(x)]
            if bad:
                messages.error(request, "فقط آدرس https معتبر پذیرفته می‌شود: " + bad[0][:60])
            else:
                Setting.put("ins_news_sources", "\n".join(lines[:8]))
                messages.success(request, "منابع اخبار الگوریتم ذخیره شد")
        return redirect(f"{request.path}?tab={tab}")
    if tab in ("backup", "update"):  # both moved into the general tab
        return redirect("/settings/?tab=general")
    extra = {}
    if tab == "general":
        from core import updater
        extra = {"camps": Rule.objects.select_related("account").order_by("-created"), "version": _version()}
        if request.user.is_superuser:
            extra.update(upd=updater.state(), upd_ok=updater.available())
    if tab == "connect":
        try:
            zernio.reconcile()
        except Exception:  # noqa: BLE001  no key / offline: show what we have
            pass
    by = {k: list(Account.objects.filter(kind=k)) for k in LIMITS}
    return render(request, "settings.html", {"tab": tab, "admins": User.objects.order_by("date_joined"), "cal": Setting.get("calendar", "jalali"),
                  "by": by, "LIMITS": LIMITS, "wa": whatsapp.status(),
                  "news_src": "\n".join(__import__("insights.news", fromlist=["x"]).sources()), **extra})


@login_required
@require_POST
def notices_read(request):
    from core.models import Notice
    Notice.objects.filter(read=False).update(read=True)
    return redirect(request.POST.get("next") or "dashboard")
