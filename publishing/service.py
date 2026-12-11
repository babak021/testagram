"""Post lifecycle: outcome from webhook/poll -> status + delete the uploaded files (they are only needed until Zernio published)."""
import os
from django.conf import settings
from .models import ScheduledPost

MAX_AHEAD_H = 72  # panel decision: schedule between 1 h and 72 h ahead
MIN_AHEAD_MIN = 60


def remove_files(sp):
    for p in [*sp.media, sp.cover] if sp.cover else sp.media:
        try:
            os.remove(os.path.join(settings.MEDIA_ROOT, os.path.basename(p)))
        except OSError:
            pass
    sp.media, sp.cover = [], ""


def finish(sp, status, error=""):
    if sp.status != "scheduled":
        return
    sp.status, sp.error = status, error[:500]
    remove_files(sp)
    sp.save(update_fields=["status", "error", "media", "cover"])


def on_event(typ, post_id, obj=None):
    sp = ScheduledPost.objects.filter(zernio_post_id=post_id).first() if post_id else None
    if not sp:
        return
    if typ == "post.published":
        finish(sp, "published")
    elif typ in ("post.failed", "post.partial"):
        err = str((obj or {}).get("error") or (obj or {}).get("platforms") or "انتشار ناموفق بود")
        finish(sp, "failed", err)


def poll(get_post, now, grace_min=15):
    """Fallback when a webhook was missed: ask Zernio about posts well past their time."""
    from datetime import timedelta
    for sp in ScheduledPost.objects.filter(status="scheduled", due_at__lt=now - timedelta(minutes=grace_min)).exclude(zernio_post_id=""):
        try:
            st = str(get_post(sp.zernio_post_id).get("status", "")).lower()
        except Exception:
            continue
        if st == "published":
            finish(sp, "published")
        elif st in ("failed", "partial"):
            finish(sp, "failed", "انتشار ناموفق بود")
