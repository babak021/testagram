import time
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from jobs.models import Job, enqueue
from jobs.worker import run_once
import automation.handlers  # noqa: F401  registers the reply handlers
import insights.ai  # noqa: F401  registers the AI analysis handler
import insights.sync  # noqa: F401  registers the analytics sync handler
import insights.news  # noqa: F401  registers the daily algorithm-news handler
import inbox.wa  # noqa: F401  registers the WhatsApp mirror handler


class Command(BaseCommand):
    help = "Run the job worker + periodic pacer/sync"

    def handle(self, *a, **kw):
        next_pace = next_sync = next_clean = next_ins = next_news = timezone.now()
        while True:
            now = timezone.now()
            if now >= next_pace:
                if not Job.objects.filter(kind="pace", status="queued").exists():
                    enqueue("pace", {})
                next_pace = now + timedelta(seconds=5)
            if now >= next_sync:
                enqueue("sync", {})
                next_sync = now + timedelta(hours=1)
            if now >= next_ins:
                enqueue("insights", {})
                next_ins = now + timedelta(hours=3)
            if now >= next_news:
                enqueue("algo_news", {})
                next_news = now + timedelta(hours=24)
            if now >= next_clean:
                Job.objects.filter(status="done", run_at__lt=now - timedelta(days=2)).delete()
                Job.objects.filter(kind="pace", status="done", run_at__lt=now - timedelta(minutes=30)).delete()  # one per 5 s: keep the table small
                next_clean = now + timedelta(minutes=30)
            if not run_once():
                time.sleep(1)
