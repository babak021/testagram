from django.db import models
from django.utils import timezone


class Job(models.Model):
    kind = models.CharField(max_length=20, db_index=True)
    payload = models.JSONField(default=dict)
    run_at = models.DateTimeField(default=timezone.now, db_index=True)
    status = models.CharField(max_length=8, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)


def enqueue(kind, payload, run_at=None):
    return Job.objects.create(kind=kind, payload=payload, run_at=run_at or timezone.now())
