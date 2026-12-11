"""Pure analysis over PostStat / DaySnap: rates, periods, health score, advice. No network."""
import re
from collections import defaultdict
from datetime import timedelta
from statistics import median
from django.utils import timezone
from .models import PostStat, DaySnap

KIND_FA = {"post": "پست", "carousel": "اسلاید", "reel": "ریلز", "story": "استوری"}
MIN_POSTS = 3  # below this nothing is scored: tiny samples lie

# Reference bands for the score (percent of reach). Instagram publishes no official numbers; these are working bands, shown as approximate.
BANDS = {"sends": (0.2, 2.0), "likes": (2.0, 8.0), "saves": (0.3, 2.0)}

ALGO_NEWS = [  # dated, from public statements by Instagram's head (Adam Mosseri)
    ("۲۰۲۵/۰۱", "سه سیگنال اصلی رتبه‌بندی: زمان تماشا، لایک و ارسال (send). لایک برای فالوورها و ارسال برای رسیدن به غیرفالوورها مهم‌تر است."),
    ("۲۰۲۶/۰۴", "محتوای بازنشر و غیراصیل برای غیرفالوورها پیشنهاد نمی‌شود؛ این قانون از ریلز به عکس و اسلاید هم رسید."),
    ("۲۰۲۶/۰۵", "برای فهم دلیل کم‌وزیاد شدن ریچ، نرخ‌های تعامل را بسنجید (نه خود ریچ) و ریچ فالوورها را از غیرفالوورها جدا ببینید."),
    ("۲۰۲۶/۱۰", "معیارهای پیشنهادی برای پیگیری: ارسال به‌ازای ریچ، لایک به‌ازای ریچ و میانگین زمان تماشا. حساب‌های تازه هم شانس دیده‌شدن دارند (breakout)."),
    ("۲۰۲۶/۱۰", "تازگی مهم است: بخش بزرگی از نمایش‌ها به محتوای کمتر از ۲۴ ساعت می‌رسد؛ ساعت انتشار را جدی بگیرید."),
]


def _pct(a, b):
    return round(a * 100 / b, 2) if b else 0.0


def rates(p):
    """Per-item rates, all as percent of reach (Instagram's own advice)."""
    r = p.reach
    inter = p.likes + p.comments + p.shares + p.saves
    return {"sends": _pct(p.shares, r), "likes": _pct(p.likes, r), "saves": _pct(p.saves, r), "comments": _pct(p.comments, r),
            "eng": _pct(inter, r), "inter": inter, "watch_s": round(p.watch_ms / 1000, 1),
            "watch_pct": round(p.watch_ms / 10 / p.duration_s, 0) if p.duration_s and p.watch_ms else None,
            "skip": p.skip_rate, "follows": p.follows}


def agg(posts):
    """Rates over a set of items: totals first, then ratio (a 10-reach post must not weigh like a 10k one)."""
    S = lambda f: sum(getattr(p, f) for p in posts)
    reach = S("reach")
    t = {"n": len(posts), "reach": reach, "views": S("views"), "likes": S("likes"), "comments": S("comments"), "shares": S("shares"),
         "saves": S("saves"), "follows": S("follows"), "profile_views": S("profile_views")}
    t.update({"sends": _pct(t["shares"], reach), "likes_r": _pct(t["likes"], reach), "saves_r": _pct(t["saves"], reach),
              "eng": _pct(t["likes"] + t["comments"] + t["shares"] + t["saves"], reach)})
    reels = [p for p in posts if p.kind == "reel" and p.skip_rate is not None]
    t["skip"] = round(sum(p.skip_rate for p in reels) / len(reels), 1) if reels else None
    w = [p for p in posts if p.kind == "reel" and p.watch_ms]
    t["watch_s"] = round(sum(p.watch_ms for p in w) / len(w) / 1000, 1) if w else None
    return t


def window(acc, days, end=None):
    end = end or timezone.now()
    start = end - timedelta(days=days)
    return start, end


def period(acc, days, back=0):
    """Totals for the last `days` days (shifted `back` periods into the past)."""
    now = timezone.now()
    end = now - timedelta(days=days * back)
    start = end - timedelta(days=days)
    posts = list(PostStat.objects.filter(account=acc, published_at__gt=start, published_at__lte=end))
    ds = list(DaySnap.objects.filter(account=acc, date__gt=start.date(), date__lte=end.date()))
    t = agg(posts)
    t["day_reach"] = sum(x.reach for x in ds)
    t["day_views"] = sum(x.views for x in ds)
    t["day_eng"] = sum(x.engagement for x in ds)
    t["gained"] = sum(x.gained for x in ds)
    t["has_days"] = bool(ds)
    t["posts"] = posts
    return t


def delta(cur, prev):
    if not prev:
        return None  # no baseline: a percentage would be fiction
    return round((cur - prev) * 100 / prev, 1)


def spark(values, w=640, h=150, pad=10):
    """SVG path for a line + its area; values may be all zero."""
    n = len(values)
    if n < 2:
        return "", ""
    mx = max(values) or 1
    pts = [(pad + i * (w - 2 * pad) / (n - 1), h - pad - v * (h - 2 * pad) / mx) for i, v in enumerate(values)]
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    return line, f"{line} L{pts[-1][0]:.1f},{h - pad} L{pts[0][0]:.1f},{h - pad} Z"


def series(acc, days):
    today = timezone.localdate()
    have = {d.date: d for d in DaySnap.objects.filter(account=acc, date__gt=today - timedelta(days=days))}
    out = []
    for i in range(days):
        day = today - timedelta(days=days - 1 - i)
        x = have.get(day)
        out.append({"date": day, "reach": x.reach if x else 0, "views": x.views if x else 0, "eng": x.engagement if x else 0, "gained": x.gained if x else 0})
    return out


def relative(post, peers):
    """Compare one item with the account's own median reach of the same kind. None when too few peers."""
    same = [p.reach for p in peers if p.kind == post.kind and p.pk != post.pk and p.reach]
    if len(same) < MIN_POSTS:
        return None
    m = median(same)
    if not m:
        return None
    ratio = post.reach / m
    return {"ratio": round(ratio, 1), "label": "بالاتر از معمول" if ratio >= 1.5 else "پایین‌تر از معمول" if ratio <= 0.6 else "نزدیک به معمول",
            "tone": "ok" if ratio >= 1.5 else "err" if ratio <= 0.6 else "warn", "median": int(m)}


def _band(v, lo_hi):
    lo, hi = lo_hi
    return max(0.0, min(1.0, (v - lo) / (hi - lo))) if hi > lo else 0.0


def health(acc, followers=None):
    """0-100 or None. Weighted, missing parts are dropped and the rest re-weighted."""
    since = timezone.now() - timedelta(days=90)
    posts = [p for p in PostStat.objects.filter(account=acc, published_at__gte=since) if p.reach]
    if len(posts) < MIN_POSTS:
        return None
    t = agg(posts)
    parts = [("ارسال به‌ازای ریچ", 25, _band(t["sends"], BANDS["sends"]), f"{t['sends']}٪"),
             ("لایک به‌ازای ریچ", 15, _band(t["likes_r"], BANDS["likes"]), f"{t['likes_r']}٪"),
             ("ذخیره به‌ازای ریچ", 10, _band(t["saves_r"], BANDS["saves"]), f"{t['saves_r']}٪")]
    if t["skip"] is not None:
        parts.append(("ماندن در ۳ ثانیهٔ اول", 20, max(0.0, min(1.0, (90 - t["skip"]) / 60)), f"{100 - t['skip']:.0f}٪"))
    recent = [p for p in posts if p.published_at >= timezone.now() - timedelta(days=28)]
    parts.append(("ثبات انتشار", 15, min(1.0, len(recent) / 12), f"{len(recent)} پست در ۴ هفته"))
    g = sum(x.gained for x in DaySnap.objects.filter(account=acc, date__gte=timezone.localdate() - timedelta(days=30)))
    if followers:
        parts.append(("رشد فالوور", 15, max(0.0, min(1.0, 0.4 + g * 100 / followers / 5)), f"{g:+d} در ۳۰ روز"))
    W = sum(p[1] for p in parts)
    score = round(sum(w * v for _, w, v, _ in parts) * 100 / W)
    return {"score": score, "parts": [{"name": n, "w": round(w * 100 / W), "v": round(v * 100), "show": s} for n, w, v, s in parts],
            "tone": "ok" if score >= 70 else "warn" if score >= 40 else "err"}


def _hashtags(t):
    return len(re.findall(r"#\w+", t or ""))


def top_traits(posts, n=3):
    """What the best items by reach share (kind, hour, caption length, hashtags) vs the rest."""
    ok = [p for p in posts if p.reach]
    if len(ok) < MIN_POSTS + 2:
        return None
    best = sorted(ok, key=lambda p: -p.reach)[:n]
    rest = [p for p in ok if p not in best]
    L = lambda ps: round(median([len(p.caption) for p in ps]))
    H = lambda ps: round(median([_hashtags(p.caption) for p in ps]))
    kinds = defaultdict(int)
    for p in best:
        kinds[p.kind] += 1
    hrs = [timezone.localtime(p.published_at).hour for p in best]
    return {"posts": best, "kinds": [(KIND_FA[k], c) for k, c in sorted(kinds.items(), key=lambda x: -x[1])], "hours": sorted(hrs),
            "cap": L(best), "cap_rest": L(rest), "tags": H(best), "tags_rest": H(rest)}


def by_kind(posts):
    out = []
    for k in ("reel", "carousel", "post", "story"):
        ps = [p for p in posts if p.kind == k]
        if ps:
            a = agg(ps)
            a["kind"] = k
            a["label"] = KIND_FA[k]
            a["avg_reach"] = round(a["reach"] / a["n"])
            out.append(a)
    return out


def best_slots(posts, k=3):
    """Day-of-week/hour (Tehran time) with the best average engagement rate, only slots seen at least twice."""
    g = defaultdict(list)
    for p in posts:
        if p.reach:
            lt = timezone.localtime(p.published_at)
            g[((lt.weekday() + 2) % 7, lt.hour)].append(rates(p)["eng"])  # 0 = Saturday
    rows = [(d, h, round(sum(v) / len(v), 1), len(v)) for (d, h), v in g.items() if len(v) >= 2]
    return sorted(rows, key=lambda r: -r[2])[:k]


DAYS = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]


def advice(acc, followers=None):
    """Prioritised, numeric, rule-based tips. Each: level err|warn|tip|ok, title, why, do."""
    now = timezone.now()
    posts = list(PostStat.objects.filter(account=acc, published_at__gte=now - timedelta(days=90)))
    live = [p for p in posts if p.reach]
    out = []
    add = lambda lv, title, why, do="": out.append({"level": lv, "title": title, "why": why, "do": do})
    if len(live) < MIN_POSTS:
        add("tip", "داده کافی نیست", f"فقط {len(live)} پست با ریچ ثبت شده. با {MIN_POSTS} پست یا بیشتر، تحلیل شروع می‌شود.", "چند پست یا ریلز منتشر کنید و چند روز بعد دوباره به‌روزرسانی بزنید.")
        return out
    a = agg(live)
    if followers is not None and followers < 100:
        add("tip", "آمار مخاطب هنوز بسته است", f"فالوور فعلی {followers}. اینستاگرام سن، جنس و ساعت آنلاین را فقط بالای ۱۰۰ فالوور می‌دهد.", "تا رسیدن به ۱۰۰ فالوور روی ریلز و ارسال‌شدنی‌بودن محتوا تمرکز کنید.")
    # sends per reach: the strongest signal for non-followers
    if a["sends"] < 0.5:
        add("err", "ارسال به‌ازای ریچ پایین است", f"{a['sends']}٪ (هدف حداقل ۰٫۵٪ و خوب بالای ۲٪). ارسال مهم‌ترین سیگنال برای دیده‌شدن توسط غیرفالوورهاست.",
            "محتوایی بسازید که آدم‌ها برای دوستشان بفرستند: نکتهٔ کاربردی، مقایسه، لیست یا چیزی که «این دقیقاً توئه». در انتها بنویسید «برای کسی بفرست که ...».")
    elif a["sends"] >= 2:
        add("ok", "ارسال به‌ازای ریچ عالی است", f"{a['sends']}٪. این الگو را تکرار کنید.", "پست‌های برتر را در تب «پست‌ها» ببینید و فرمولشان را تکرار کنید.")
    if a["likes_r"] < 2:
        add("warn", "لایک به‌ازای ریچ پایین است", f"{a['likes_r']}٪. لایک برای دیده‌شدن نزد فالوورها مهم‌تر است.", "اولین خط کپشن و کاور را قوی‌تر کنید و در انتها یک سؤال ساده بپرسید.")
    if a["saves_r"] < 0.3:
        add("tip", "ذخیره کم است", f"{a['saves_r']}٪. ذخیره نشانهٔ محتوای ارزشمند و ماندگار است.", "اسلاید آموزشی یا چک‌لیست بسازید و در اسلاید آخر بنویسید «برای بعد ذخیره کن».")
    reels = [p for p in live if p.kind == "reel"]
    if reels:
        ra = agg(reels)
        if ra["skip"] is not None and ra["skip"] > 60:
            add("err", "بیشتر بینندگان ریلز در ۳ ثانیه اول می‌روند", f"میانگین نرخ خروج {ra['skip']}٪ (خوب: زیر ۵۰٪).", "ثانیهٔ اول را با نتیجه یا سؤال شروع کنید؛ مقدمه و لوگو حذف شود؛ متن روی تصویر همان لحظهٔ اول باشد.")
        pcts = [rates(p)["watch_pct"] for p in reels if rates(p)["watch_pct"] is not None]
        if pcts and median(pcts) < 35:
            add("warn", "ریلزها تا آخر دیده نمی‌شوند", f"میانه: بینندگان فقط {median(pcts):.0f}٪ از طول ریلز را می‌بینند.", "ریلز را کوتاه‌تر کنید (۷ تا ۱۵ ثانیه) و حرف اصلی را زودتر بگویید.")
    kinds = [k for k in by_kind(live) if k["n"] >= 2]
    if len(kinds) >= 2:
        bk, wk = max(kinds, key=lambda k: k["avg_reach"]), min(kinds, key=lambda k: k["avg_reach"])
        if wk["avg_reach"] and bk["avg_reach"] / wk["avg_reach"] >= 1.8:
            add("tip", f"{bk['label']} {bk['avg_reach'] / wk['avg_reach']:.1f} برابر {wk['label']} ریچ می‌گیرد",
                f"میانگین ریچ {bk['label']}: {bk['avg_reach']}، {wk['label']}: {wk['avg_reach']}.", f"سهم {bk['label']} را در برنامه بیشتر کنید.")
    rec = [p for p in live if p.published_at >= now - timedelta(days=28)]
    perw = len(rec) / 4
    if perw < 2:
        add("warn", "انتشار کم است", f"میانگین {perw:.1f} پست در هفته در ۴ هفتهٔ اخیر. الگوریتم به ثبات پاداش می‌دهد.", "حداقل ۳ پست در هفته (ترجیحاً ۲ ریلز) برنامه‌ریزی کنید.")
    slots = best_slots(live)
    if slots:
        d, h, e, n = slots[0]
        add("tip", "بهترین زمان انتشار شما", f"{DAYS[d]} حوالی ساعت {h}:۰۰ با میانگین تعامل {e}٪ (از {n} پست).", "پست‌های مهم را در این بازه زمان‌بندی کنید.")
    tr = top_traits(live)
    if tr and tr["cap"] and tr["cap_rest"] and abs(tr["cap"] - tr["cap_rest"]) > 80:
        longer = tr["cap"] > tr["cap_rest"]
        add("tip", "کپشن پست‌های برتر " + ("بلندتر" if longer else "کوتاه‌تر") + " است", f"میانهٔ طول کپشن برترین‌ها {tr['cap']} حرف، بقیه {tr['cap_rest']}.",
            "در پست بعدی همین طول را امتحان کنید.")
    trials = [p for p in reels if p.trial]
    if trials and len(trials) < len(reels):
        tm = median([p.reach for p in trials]); nm = median([p.reach for p in reels if not p.trial])
        add("tip", "ترایل ریلز در برابر ریلز معمولی", f"میانهٔ ریچ ترایل {int(tm)} و ریلز معمولی {int(nm)}.", "ترایل را برای تست ایده بزنید و فقط ایده‌های برنده را برای فالوورها منتشر کنید.")
    cur, prev = period(acc, 30), period(acc, 30, 1)
    if prev["day_reach"] and cur["day_reach"] < prev["day_reach"] * 0.7:
        add("err", "ریچ نسبت به ۳۰ روز قبل افت کرده", f"{delta(cur['day_reach'], prev['day_reach'])}٪ نسبت به دورهٔ قبل.", "بررسی کنید فرکانس یا قالب انتشار عوض شده؟ پست‌های برتر دورهٔ قبل را دوباره بسازید.")
    if cur["gained"] < 0:
        add("warn", "فالوور خالص منفی است", f"{cur['gained']} در ۳۰ روز.", "محتوا یا لحن را با پست‌های قبلی که فالوور آورده‌اند مقایسه کنید.")
    order = {"err": 0, "warn": 1, "tip": 2, "ok": 3}
    return sorted(out, key=lambda x: order[x["level"]])
