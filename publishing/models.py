from django.db import models


class ScheduledPost(models.Model):
    TYPES = [("post", "پست"), ("carousel", "اسلاید"), ("reel", "ریلز"), ("story", "استوری")]
    STATUS = [("scheduled", "زمان‌بندی‌شده"), ("published", "منتشر شد"), ("failed", "خطا")]
    accounts = models.ManyToManyField("channels_.Account", limit_choices_to={"kind": "ig"})
    type = models.CharField(max_length=10, choices=TYPES, default="post")
    caption = models.TextField(blank=True, max_length=2200)
    media = models.JSONField(default=list)  # ["/media/x.jpg", ...]
    due_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=STATUS, default="scheduled")
    trial = models.BooleanField(default=False)  # IG trial reel: shown to non-followers first
    graduation = models.CharField(max_length=14, blank=True)  # MANUAL | SS_PERFORMANCE
    cover = models.CharField(max_length=120, blank=True)  # reel/trial cover image path
    thumb_ms = models.PositiveIntegerField(default=0)  # or: frame offset from video start
    zernio_post_id = models.CharField(max_length=64, blank=True)
    error = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_at"]
