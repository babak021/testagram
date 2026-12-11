"""View-model helpers for analytics charts (pure Python, SVG/CSS only, no JS libs)."""
from collections import defaultdict
from django.utils import timezone
from . import engine

PAL = {"reach": "#7C3AED", "views": "#3B82F6", "eng": "#EC4899", "gained": "#14B8A6", "fol": "#F59E0B"}
KIND_COL = {"reel": "#EC4899", "carousel": "#7C3AED", "post": "#3B82F6", "story": "#F59E0B"}


def chart(vals, dates, w=640, h=150, pad=10):
    """Full-size line chart (oldest value first). Newest is plotted left, like engine.spark (RTL axis)."""
    n = len(vals)
    rev = vals[::-1]
    line, area = engine.spark(rev, w, h, pad)
    if not line or not any(vals):
        return None
    mx = max(vals)
    j = vals.index(mx)
    i = n - 1 - j
    x = pad + i * (w - 2 * pad) / (n - 1)
    y = h - pad - mx * (h - 2 * pad) / mx
    return {"line": line, "area": area, "max": mx, "mid": round(mx / 2), "avg": round(sum(vals) / n), "total": sum(vals),
            "px": round(x * 100 / w, 1), "py": round(y * 100 / h, 1), "pdate": dates[j]}


def mini(vals):
    if len(vals) < 2 or not any(vals):
        return None
    line, area = engine.spark(vals[::-1], 120, 38, 3)
    return {"line": line, "area": area}


def donut(posts):
    by = defaultdict(int)
    for p in posts:
        by[p.kind] += p.reach
    tot = sum(by.values())
    if not tot:
        return None
    rows, acc, stops = [], 0.0, []
    for k in ("reel", "carousel", "post", "story"):
        if by.get(k):
            pc = by[k] * 100 / tot
            rows.append({"label": engine.KIND_FA[k], "pct": round(pc), "reach": by[k], "col": KIND_COL[k]})
            stops.append(f"{KIND_COL[k]} {acc:.2f}% {acc + pc:.2f}%")
            acc += pc
    return {"rows": rows, "css": "conic-gradient(" + ",".join(stops) + ")", "total": tot, "top": max(rows, key=lambda r: r["pct"])}


def weekday(posts):
    g = defaultdict(list)
    for p in posts:
        if p.reach:
            g[(timezone.localtime(p.published_at).weekday() + 2) % 7].append(p.reach)
    if not g:
        return None
    avg = {d: round(sum(v) / len(v)) for d, v in g.items()}
    mx = max(avg.values()) or 1
    best = max(avg, key=avg.get)
    return {"rows": [{"name": engine.DAYS[d], "v": avg.get(d, 0), "h": round(avg.get(d, 0) * 100 / mx), "n": len(g.get(d, [])), "best": d == best} for d in range(7)],
            "best": engine.DAYS[best], "best_v": avg[best]}


BENCH = [("sends", "ارسال برای دیگران", "sends", (0.2, 2.0), "#EC4899", "درصدی از بینندگان که پست را برای دیگران فرستاده‌اند. قوی‌ترین نشانهٔ ارزش محتوا؛ بالای ۱٪ عالی است."),
         ("likes_r", "لایک", "likes", (2.0, 8.0), "#F59E0B", "نسبت لایک به ریچ. بین ۲ تا ۸ درصد معمول است و بالاتر یعنی محتوا سلیقهٔ مخاطب را گرفته."),
         ("saves_r", "ذخیره", "saves", (0.3, 2.0), "#7C3AED", "نشان می‌دهد مخاطب محتوا را برای بعد ارزشمند دانسته؛ بالای ۱٪ خیلی خوب است."),
         ("eng", "نرخ تعامل کل", "eng", (1.0, 10.0), "#14B8A6", "مجموع لایک، کامنت، ارسال و ذخیره نسبت به ریچ؛ نمای کلی از جذابیت محتوا.")]


def gauges(cur):
    """Bar fills against the «excellent» line (hi); colour follows the verdict, never the metric."""
    out = []
    for key, label, _, (lo, hi), _col, hint in BENCH:
        v = cur[key]
        mid = (lo + hi) / 2
        verdict, tone, col = (("عالی", "ok", "#10B981") if v >= hi else ("خوب", "ok", "#34D399") if v >= mid else
                              ("معمولی", "warn", "#F59E0B") if v >= lo else ("نیاز به بهبود", "err", "#F43F5E"))
        out.append({"label": label, "v": round(v, 1), "p": min(100, max(4, round(v * 100 / hi))) if v else 0, "lo": round(lo * 100 / hi), "col": col,
                    "hint": hint, "verdict": verdict, "tone": tone, "line": f"بازهٔ معمول {lo:g} تا {hi:g} درصد"})
    return out


def funnel(cur):
    rows = [("لایک", cur["likes"], "#F59E0B"), ("ذخیره", cur["saves"], "#7C3AED"), ("ارسال", cur["shares"], "#EC4899"),
            ("کامنت", cur["comments"], "#3B82F6"), ("فالو از پست", cur["follows"], "#14B8A6"), ("بازدید پروفایل", cur["profile_views"], "#6366F1")]
    mx = max((r[1] for r in rows), default=0)
    if not mx:
        return None
    return [{"label": a, "v": b, "h": max(3, round(b * 100 / mx)), "col": c, "pct": round(b * 100 / cur["reach"], 1) if cur["reach"] else 0} for a, b, c in rows]


def insights(cur, prev, days, ser, kinds, wd, ch):
    """Short plain-Persian findings computed from the numbers."""
    out = []
    d = engine.delta(cur["day_reach"], prev["day_reach"])
    if d is not None and cur["day_reach"]:
        out.append(("ok" if d >= 0 else "err", f"ریچ شما در {days} روز اخیر {abs(d):g}٪ {'بیشتر' if d >= 0 else 'کمتر'} از دورهٔ قبل بوده است."))
    if ch:
        out.append(("tip", f"بیشترین ریچ روزانه {ch['max']:,} نفر بود و میانگین روزانه {ch['avg']:,} نفر است."))
    if kinds:
        b = max(kinds, key=lambda k: k["avg_reach"])
        out.append(("ok", f"قالب «{b['label']}» با میانگین {b['avg_reach']:,} ریچ برای هر مورد، بهترین عملکرد را داشته است."))
    if wd and wd["best_v"]:
        out.append(("tip", f"پست‌های روز «{wd['best']}» به‌طور میانگین بیشترین ریچ را گرفته‌اند."))
    g = cur["gained"]
    if cur["has_days"]:
        out.append(("ok" if g >= 0 else "err", f"خالص فالوور در این بازه {'+' if g > 0 else ''}{g} نفر بوده است."))
    return out


def fa_nums(items):
    """Replace ASCII digits by Persian in the text part of insights."""
    t = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
    return [(lvl, s.translate(t)) for lvl, s in items]
