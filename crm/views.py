"""Small CRM: who the customers are (collected from the chats), a few facts the operator adds, and simple statistics. No orders, no money."""
import datetime as dt
import re
from collections import Counter
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, Min, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from automation.models import Contact, Inbound, Outbound, Run
from channels_.models import Account
from .models import Profile

STAGES = Profile.STAGES
STAGE_COL = {"new": "#3B82F6", "interested": "#F59E0B", "talking": "#8B5CF6", "customer": "#10B981", "lost": "#9CA3AF"}
PLAT = {"ig": ("اینستاگرام", "#E1306C"), "wa": ("واتس‌اپ", "#22C55E"), "tg": ("تلگرام", "#3B82F6")}
_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
MAX_TAGS, TAG_LEN = 8, 24


def clean_tags(raw):
    out = []
    for t in re.split(r"[,،\n]", raw or ""):
        t = re.sub(r"\s+", " ", t).strip()[:TAG_LEN]
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


class ProfileForm(forms.Form):
    stage = forms.ChoiceField(choices=STAGES)
    tags = forms.CharField(required=False, max_length=400)
    phone = forms.CharField(required=False, max_length=20)
    email = forms.EmailField(required=False, error_messages={"invalid": "ایمیل معتبر نیست"})
    city = forms.CharField(required=False, max_length=60)
    note = forms.CharField(required=False, max_length=2000)
    follow_at = forms.CharField(required=False, max_length=10)

    def clean_phone(self):
        p = (self.cleaned_data["phone"] or "").translate(_DIG).strip()
        if not p:
            return ""
        digits = re.sub(r"[\s\-()]", "", p)
        if not re.fullmatch(r"\+?\d{7,15}", digits):
            raise forms.ValidationError("شمارهٔ تلفن معتبر نیست")
        return digits

    def clean_follow_at(self):
        v = (self.cleaned_data["follow_at"] or "").translate(_DIG).strip()
        if not v:
            return None
        try:
            return dt.date.fromisoformat(v)
        except ValueError:
            raise forms.ValidationError("تاریخ پیگیری معتبر نیست")


def _source(contact):
    r = Run.objects.filter(contact=contact).select_related("rule").order_by("created").first()
    return r.rule.name if r else ""


@login_required
def customers(request):
    g = request.GET
    qs = Contact.objects.select_related("account", "profile").annotate(
        first=Min("inbound__created"), last=Max("inbound__created"), n=Count("inbound", distinct=True))
    if g.get("q"):
        q = g["q"].strip()[:60]
        qs = qs.filter(Q(name__icontains=q) | Q(username__icontains=q) | Q(phone__icontains=q) | Q(profile__email__icontains=q) | Q(profile__city__icontains=q))
    if g.get("p") in PLAT:
        qs = qs.filter(account__kind=g["p"])
    st = g.get("stage", "")
    if st == "new":
        qs = qs.filter(Q(profile__isnull=True) | Q(profile__stage="new"))
    elif st in STAGE_COL:
        qs = qs.filter(profile__stage=st)
    if g.get("tag"):
        qs = qs.filter(profile__tags__contains=[g["tag"][:TAG_LEN]])
    today = timezone.localdate()
    if g.get("follow") == "1":
        qs = qs.filter(profile__follow_at__lte=today)
    page = Paginator(qs.order_by("-last", "-id"), 30).get_page(g.get("page"))
    rows = [{"c": c, "stage": c.profile.stage if hasattr(c, "profile") else "new", "tags": c.profile.tags if hasattr(c, "profile") else [],
             "due": hasattr(c, "profile") and c.profile.follow_at is not None and c.profile.follow_at <= today} for c in page]
    counts = Counter()
    for s in Contact.objects.values_list("profile__stage", flat=True):
        counts[s or "new"] += 1
    due = Profile.objects.filter(follow_at__lte=today).count()
    keep = {k: v for k, v in g.items() if k != "page" and v}
    return render(request, "crm.html", {"page": page, "rows": rows, "stages": [(k, v, counts[k], STAGE_COL[k]) for k, v in STAGES], "plats": [(k, v[0]) for k, v in PLAT.items()],
                                        "total": sum(counts.values()), "due": due, "f": g, "qs": "&".join(f"{k}={v}" for k, v in keep.items()), "section": "crm",
                                        "all_tags": sorted({t for ts in Profile.objects.values_list("tags", flat=True) for t in ts})[:40]})


@login_required
def customer(request, pk):
    c = get_object_or_404(Contact.objects.select_related("account"), pk=pk)
    prof = Profile.objects.filter(contact=c).first()
    form = None
    if request.method == "POST":
        form = ProfileForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            p = prof or Profile(contact=c)
            p.stage, p.tags, p.email, p.city, p.note, p.follow_at = d["stage"], clean_tags(d["tags"]), d["email"], d["city"].strip(), d["note"].strip(), d["follow_at"]
            p.save()
            if d["phone"] != c.phone:
                c.phone = d["phone"]
                c.save(update_fields=["phone"])
            messages.success(request, "اطلاعات مشتری ذخیره شد")
            return redirect("crm_one", pk=c.pk)
    ins = list(Inbound.objects.filter(contact=c).order_by("-created")[:8])
    agg = Inbound.objects.filter(contact=c).aggregate(n=Count("id"), first=Min("created"), last=Max("created"))
    kinds = Counter(Inbound.objects.filter(contact=c).values_list("kind", flat=True))
    runs = list(Run.objects.filter(contact=c).select_related("rule").order_by("-created")[:6])
    return render(request, "crm_one.html", {"c": c, "p": prof, "form": form, "ins": ins, "agg": agg, "kinds": kinds, "runs": runs, "source": _source(c), "stages": STAGES,
                                            "sent": Outbound.objects.filter(contact=c, status="sent").count(), "section": "crm",
                                            "tags_txt": "، ".join(prof.tags) if prof else "", "post": request.POST if form else None})


@login_required
def stats(request):
    days = 30 if request.GET.get("days") != "7" else 7
    now = timezone.now()
    total = Contact.objects.count()
    base = Contact.objects.annotate(first=Min("inbound__created"), last=Max("inbound__created"))
    stage = Counter(s or "new" for s in Contact.objects.values_list("profile__stage", flat=True))
    plat = Counter(Contact.objects.values_list("account__kind", flat=True))
    weeks = []
    mon = timezone.localtime(now).date() - dt.timedelta(days=timezone.localtime(now).date().weekday())
    for i in range(7, -1, -1):
        a = mon - dt.timedelta(weeks=i)
        n = base.filter(first__date__gte=a, first__date__lt=a + dt.timedelta(days=7)).count()
        weeks.append({"d": a, "n": n})
    wmax = max([w["n"] for w in weeks] + [1])
    for w in weeks:
        w["h"] = max(4, round(w["n"] * 100 / wmax)) if w["n"] else 0
    src = Counter()
    first_run = {}
    for cid, name in Run.objects.order_by("created").values_list("contact_id", "rule__name"):
        first_run.setdefault(cid, name)
    src.update(first_run.values())
    tags = Counter(t for ts in Profile.objects.values_list("tags", flat=True) for t in ts)
    new_n = base.filter(first__gte=now - dt.timedelta(days=days)).count()
    active = base.filter(last__gte=now - dt.timedelta(days=days)).count()
    got_phone = Contact.objects.exclude(phone="").count()
    got_mail = Profile.objects.exclude(email="").count()
    mx = max(stage.values(), default=1)
    stage_rows = [{"k": k, "label": v, "n": stage[k], "col": STAGE_COL[k], "w": round(stage[k] * 100 / total) if total and stage[k] else 0, "pct": round(stage[k] * 100 / total) if total else 0} for k, v in STAGES]
    stops, acc = [], 0.0
    plat_rows = []
    for k, (label, col) in PLAT.items():
        if plat[k]:
            pc = plat[k] * 100 / total
            stops.append(f"{col} {acc:.2f}% {acc + pc:.2f}%")
            plat_rows.append({"label": label, "n": plat[k], "pct": round(pc), "col": col})
            acc += pc
    smax = max(src.values(), default=1)
    return render(request, "crm_stats.html", {
        "days": days, "total": total, "new_n": new_n, "active": active, "got_phone": got_phone, "got_mail": got_mail,
        "phone_pct": round(got_phone * 100 / total) if total else 0, "stage_rows": stage_rows, "weeks": weeks, "plat_rows": plat_rows,
        "plat_css": "conic-gradient(" + ",".join(stops) + ")" if stops else "", "section": "crm",
        "sources": [{"name": n, "n": c, "w": round(c * 100 / smax)} for n, c in src.most_common(6)], "tags": tags.most_common(8),
        "due": Profile.objects.filter(follow_at__lte=timezone.localdate()).count(), "customers": stage["customer"],
        "conv": round(stage["customer"] * 100 / total, 1) if total else 0})
