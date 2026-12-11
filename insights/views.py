from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from django.core.cache import cache
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from channels_ import zernio
from channels_.models import Account
from django.http import JsonResponse
from jobs.models import enqueue
from . import engine, news, sync, viz
from .models import PostStat, DaySnap, AiReport

TABS = [("overview", "نمای کلی"), ("posts", "پست‌ها"), ("content", "محتوا"), ("audience", "مخاطب"), ("advice", "راهکارها")]
RANGES = [(7, "هفتگی"), (30, "ماهانه"), (90, "سه‌ماهه")]


def _acc(request):
    accs = list(Account.objects.filter(kind="ig"))
    pk = request.GET.get("account") or request.POST.get("account")
    acc = next((a for a in accs if str(a.pk) == pk), accs[0] if accs else None)
    return acc, accs


def _followers(acc):
    d = DaySnap.objects.filter(account=acc, followers__isnull=False).order_by("-date").first()
    return d.followers if d else None


def _fetch(acc, path, **q):
    return zernio.call("GET", path, base=zernio.V1, params={"accountId": acc.external_id, **q})


def _audience(acc):
    """Demographics (4 breakdowns) + online hours: independent provider calls, run together and cached 10 min. A failure only hides that block (needs 100+ followers)."""
    key = f"aud:{acc.pk}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    jobs = {br: ("/analytics/instagram/demographics", {"metric": "engaged_audience_demographics", "breakdown": br}) for br in ("age", "gender", "city", "country")}
    jobs["online"] = ("/analytics/instagram/online-followers", {})

    def one(item):
        try:
            return item[0], _fetch(acc, item[1][0], **item[1][1])
        except Exception:  # noqa: BLE001 - provider hiccup must not break the page
            return item[0], {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        got = dict(ex.map(one, jobs.items()))
    demo = {br: (got[br].get("demographics") or {}).get(br) or [] for br in ("age", "gender", "city", "country")}
    hours = [0.0] * 24
    for day in got["online"].get("days") or []:
        raw = day.get("hours")
        for h, val in (raw.items() if isinstance(raw, dict) else enumerate(raw or [])):
            try:
                hours[int(h) % 24] += float(val)
            except (TypeError, ValueError):
                pass
    mx = max(hours) or 1
    out = (demo, [{"h": i, "v": round(x * 100 / mx)} for i, x in enumerate(hours)] if any(hours) else [])
    cache.set(key, out, 600)
    return out


@login_required
def analytics_page(request):
    acc, accs = _acc(request)
    tab = request.GET.get("tab", "overview")
    tab = tab if tab in dict(TABS) else "overview"
    try:
        days = int(request.GET.get("days", 30))
    except ValueError:
        days = 30
    days = days if days in dict(RANGES) else 30
    ctx = {"tabs": TABS, "ranges": RANGES, "tab": tab, "days": days, "acc": acc, "accs": accs, "news": news.show() if tab == "advice" else []}
    if not acc:
        return render(request, "analytics.html", ctx)
    fol = _followers(acc)
    ctx["followers"] = fol
    last = PostStat.objects.filter(account=acc).order_by("-synced").first()
    ctx["synced"] = last.synced if last else None
    ctx["empty"] = not PostStat.objects.filter(account=acc).exists()
    now = timezone.now()
    if tab == "overview":
        cur, prev = engine.period(acc, days), engine.period(acc, days, 1)
        ser = engine.series(acc, days)
        line, area = engine.spark([x["reach"] for x in reversed(ser)])  # RTL: oldest day on the right
        l2, a2 = engine.spark([x["eng"] for x in reversed(ser)])
        cards = []
        for key, label, dk in (("reach", "ریچ", "day_reach"), ("views", "نمایش", "day_views"), ("eng", "تعامل", "day_eng"), ("gained", "فالوور خالص", "gained")):
            c, p = cur[dk], prev[dk]
            cards.append({"label": label, "v": c, "d": engine.delta(c, p) if key != "gained" else None, "prev": p, "key": key})
        ctx.update(cur=cur, prev=prev, cards=cards, line=line, area=area, line2=l2, area2=a2, ser=ser,
                   health=engine.health(acc, fol), top=sorted(cur["posts"], key=lambda p: -p.reach)[:5], tips=engine.advice(acc, fol)[:4],
                   from_d=ser[0]["date"] if ser else None, to_d=ser[-1]["date"] if ser else None)
        dates = [x["date"] for x in ser]
        ch_r = viz.chart([x["reach"] for x in ser], dates)
        ch_e = viz.chart([x["eng"] for x in ser], dates)
        p90 = list(PostStat.objects.filter(account=acc, published_at__gte=now - timedelta(days=90)))
        kinds90 = engine.by_kind([p for p in p90 if p.reach])
        wd = viz.weekday(p90)
        for c in cards:
            c["mini"] = viz.mini([x[{"reach": "reach", "views": "views", "eng": "eng", "gained": "gained"}[c["key"]]] for x in ser])
            c["col"] = viz.PAL[c["key"]]
        ctx.update(ch_r=ch_r, ch_e=ch_e, donut=viz.donut(cur["posts"]), wd=wd, gauges=viz.gauges(cur), funnel=viz.funnel(cur),
                   notes=viz.fa_nums(viz.insights(cur, prev, days, ser, kinds90, wd, ch_r)))
    elif tab == "posts":
        kind = request.GET.get("kind", "")
        qs = PostStat.objects.filter(account=acc)
        if kind in dict(PostStat.KINDS):
            qs = qs.filter(kind=kind)
        if request.GET.get("trial") == "1":
            qs = qs.filter(trial=True)
        sort = request.GET.get("sort", "date")
        posts = list(qs[:300])
        every = list(PostStat.objects.filter(account=acc))
        rows = [{"p": p, "r": engine.rates(p), "rel": engine.relative(p, every)} for p in posts]
        key = {"reach": lambda x: -x["p"].reach, "sends": lambda x: -x["r"]["sends"], "eng": lambda x: -x["r"]["eng"], "saves": lambda x: -x["r"]["saves"]}.get(sort)
        if key:
            rows.sort(key=key)
        ctx.update(rows=rows, kind=kind, sort=sort, trial=request.GET.get("trial") == "1", kinds=PostStat.KINDS)
    elif tab == "content":
        posts = list(PostStat.objects.filter(account=acc, published_at__gte=now - timedelta(days=90)))
        ctx.update(kinds_t=engine.by_kind([p for p in posts if p.reach]), slots=[(engine.DAYS[d], h, e, n) for d, h, e, n in engine.best_slots(posts, 5)],
                   traits=engine.top_traits(posts), n90=len(posts), donut=viz.donut(posts), wd=viz.weekday(posts))
    elif tab == "audience":
        demo, online = _audience(acc)
        groups = []
        for key, title in (("age", "سن"), ("gender", "جنسیت"), ("city", "شهر"), ("country", "کشور")):
            rows = demo.get(key) or []
            tot = sum(float(r.get("value") or 0) for r in rows) or 1
            fix = {"F": "زن", "M": "مرد", "U": "نامشخص"}
            groups.append({"title": title, "rows": [{"name": fix.get(str(r.get("name") or r.get("dimension") or r.get("key")), r.get("name") or r.get("dimension") or r.get("key")),
                                                     "pct": round(float(r.get("value") or 0) * 100 / tot)} for r in rows[:8]]})
        ctx.update(demo=demo, groups=groups, online=online)
    elif tab == "advice":
        ctx.update(tips=engine.advice(acc, fol), health=engine.health(acc, fol))
    return render(request, "analytics.html", ctx)


@login_required
def analytics_post(request, pk):
    p = get_object_or_404(PostStat, pk=pk)
    every = list(PostStat.objects.filter(account=p.account))
    r = engine.rates(p)
    same = [engine.rates(x) for x in every if x.kind == p.kind and x.pk != p.pk and x.reach]
    avg = lambda k: round(sum(x[k] for x in same) / len(same), 2) if len(same) >= engine.MIN_POSTS else None
    cmp_ = [{"label": l, "v": r[k], "avg": avg(k)} for l, k in (("ارسال به‌ازای ریچ", "sends"), ("لایک به‌ازای ریچ", "likes"), ("ذخیره به‌ازای ریچ", "saves"), ("نرخ تعامل", "eng"))]
    notes = []
    if p.kind == "reel" and p.skip_rate is not None:
        notes.append(("err" if p.skip_rate > 60 else "ok" if p.skip_rate < 40 else "warn", f"{p.skip_rate:.0f}٪ بینندگان در ۳ ثانیه اول رفتند."))
    if r["sends"] >= 2:
        notes.append(("ok", "ارسال به‌ازای ریچ بالاست؛ این محتوا شانس پیشنهاد به غیرفالوورها دارد."))
    elif p.reach >= 50 and r["sends"] < 0.3:
        notes.append(("warn", "ارسال کم است؛ محتوا هنوز «فرستادنی» نشده."))
    if p.reach and p.views and p.views / p.reach > 1.6:
        notes.append(("ok", f"هر نفر به‌طور میانگین {p.views / p.reach:.1f} بار دیده؛ تماشای دوباره دارد."))
    return render(request, "analytics_post.html", {"p": p, "r": r, "rel": engine.relative(p, every), "cmp": cmp_, "notes": notes,
                                                  "tab": "posts", "tabs": TABS, "days": 30, "ai_post": p.pk, "ranges": RANGES, "acc": p.account, "accs": [p.account]})


@login_required
@require_POST
def analytics_refresh(request):
    acc, _ = _acc(request)
    if acc:
        try:
            zernio.sync_external(acc.external_id)
        except Exception:
            pass
        res = sync.sync_account(acc)
        bad = [v for v in res.values() if isinstance(v, str)]
        if bad:
            messages.error(request, "به‌روزرسانی کامل نشد؛ کمی بعد دوباره امتحان کنید")
        else:
            messages.success(request, f"آنالیز به‌روز شد ({res.get('posts', 0)} مورد)")
    return redirect(request.POST.get("next") or "analytics")


@login_required
@require_POST
def ai_start(request):
    acc, _ = _acc(request)
    if not acc:
        return JsonResponse({"error": "اکانتی وصل نیست"}, status=400)
    post = PostStat.objects.filter(pk=request.POST.get("post") or 0, account=acc).first() if request.POST.get("post") else None
    try:
        days = int(request.POST.get("days", 30))
    except ValueError:
        days = 30
    recent = AiReport.objects.filter(account=acc, post=post, status="pending", created__gte=timezone.now() - timedelta(minutes=5)).first()
    rep = recent or AiReport.objects.create(account=acc, post=post, days=days if days in dict(RANGES) else 30)
    if not recent:
        enqueue("insights_ai", {"id": rep.pk})
    return JsonResponse({"id": rep.pk})


@login_required
def ai_status(request, pk):
    r = get_object_or_404(AiReport, pk=pk)
    return JsonResponse({"status": r.status, "text": r.text, "error": r.error})
