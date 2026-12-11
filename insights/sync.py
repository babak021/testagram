"""Pull Instagram analytics from the provider into PostStat / DaySnap (the only place that parses its analytics shape)."""
from datetime import timedelta, date
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from channels_ import zernio
from channels_.models import Account
from jobs.worker import handler
from .models import PostStat, DaySnap


def _kind(p):
    pt = (p.get("mediaProductType") or "").upper()
    if pt == "STORY":
        return "story"
    if pt == "REELS" or (not pt and p.get("mediaType") == "video"):
        return "reel"
    return "carousel" if p.get("mediaType") == "carousel" or len(p.get("mediaItems") or []) > 1 else "post"


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def sync_posts(acc, days=365):
    from publishing.models import ScheduledPost
    trials = set(ScheduledPost.objects.filter(trial=True).exclude(zernio_post_id="").values_list("zernio_post_id", flat=True))
    frm = (timezone.now() - timedelta(days=days)).date().isoformat()
    n, page, seen = 0, 1, set()
    while page <= 20:
        r = zernio.call("GET", "/analytics", base=zernio.V1, params={"accountId": acc.external_id, "platform": "instagram", "fromDate": frm,
                                                                      "limit": 100, "page": page, "sortBy": "date", "order": "desc"})
        for p in r.get("posts") or []:
            a = p.get("analytics") or {}
            at = parse_datetime(p.get("publishedAt") or "")
            pid = p.get("platformPostId") or p.get("_id") or ""
            if not at or not pid or zernio.gone(p):
                continue
            seen.add(pid)
            PostStat.objects.update_or_create(account=acc, ext_id=pid, defaults=dict(
                kind=_kind(p), trial=(p.get("latePostId") or "") in trials and bool(p.get("latePostId")), published_at=at,
                caption=(p.get("content") or "")[:2200], thumb=(p.get("thumbnailUrl") or "")[:1000], url=(p.get("platformPostUrl") or "")[:500],
                reach=_int(a.get("reach")), views=_int(a.get("views") or a.get("impressions")), likes=_int(a.get("likes")), comments=_int(a.get("comments")),
                shares=_int(a.get("shares")), saves=_int(a.get("saves")), follows=_int(a.get("follows")), profile_views=_int(a.get("profileViews")),
                watch_ms=_int(a.get("igReelsAvgWatchTime")), skip_rate=a.get("reelsSkipRate"), duration_s=_int(a.get("videoDurationSeconds"))))
            n += 1
        if page >= int((r.get("pagination") or {}).get("pages") or 1):
            break
        page += 1
    else:
        return n  # more than 20 pages: window incomplete, never prune
    if seen:  # complete listing: what Instagram no longer reports (deleted/archived) leaves the analytics too
        PostStat.objects.filter(account=acc, published_at__gte=timezone.now() - timedelta(days=days)).exclude(ext_id__in=seen).delete()
    return n


def sync_days(acc, days=120):
    t = timezone.now().date()
    r = zernio.call("GET", "/analytics/dashboard", base=zernio.V1, params={
        "accountId": acc.external_id, "platform": "instagram", "fromDate": (t - timedelta(days=days)).isoformat(), "toDate": t.isoformat(),
        "topPosts": 1, "recentPosts": 1})
    for d in r.get("daily") or []:
        DaySnap.objects.update_or_create(account=acc, date=date.fromisoformat(d["date"]), defaults=dict(
            reach=_int(d.get("reach")), views=_int(d.get("views")), engagement=_int(d.get("engagement")), gained=int(d.get("followersGained") or 0)))
    cur = (r.get("followers") or {}).get("current")
    if cur is not None:
        DaySnap.objects.update_or_create(account=acc, date=t, defaults={"followers": _int(cur)})


def sync_account(acc):
    out = {}
    for name, fn in (("posts", sync_posts), ("days", sync_days)):
        try:
            out[name] = fn(acc)
        except zernio.ZernioError as e:
            out[name] = f"error: {e}"
    return out


@handler("insights")
def run(_p):
    for acc in Account.objects.filter(kind="ig", active=True):
        sync_account(acc)
