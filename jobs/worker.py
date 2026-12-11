import traceback
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from .models import Job

HANDLERS = {}


class Retry(Exception):
    """Reschedule without counting a failure (rate limit, throttle)."""
    def __init__(self, seconds):
        super().__init__(seconds)
        self.seconds = seconds


def handler(kind):
    def d(f):
        HANDLERS[kind] = f
        return f
    return d


def run_once():
    with transaction.atomic():
        job = (Job.objects.select_for_update(skip_locked=True)
               .filter(status="queued", run_at__lte=timezone.now()).order_by("run_at").first())
        if not job:
            return False
        try:
            HANDLERS[job.kind](job.payload)
            job.status = "done"
        except Retry as r:
            job.run_at = timezone.now() + timedelta(seconds=r.seconds)
        except Exception:
            job.attempts += 1
            job.error = traceback.format_exc()[-2000:]
            job.status = "failed" if job.attempts >= 5 else "queued"
            job.run_at = timezone.now() + timedelta(minutes=2 ** job.attempts)
        job.save()
    return True
