from django.db import models


class PostStat(models.Model):
    """Lifetime numbers of one Instagram item. Kept locally: stories vanish after 24 h and history must not depend on the provider."""
    KINDS = [("post", "پست"), ("carousel", "اسلاید"), ("reel", "ریلز"), ("story", "استوری")]
    account = models.ForeignKey("channels_.Account", on_delete=models.CASCADE, related_name="stats")
    ext_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=10, choices=KINDS, default="post")
    trial = models.BooleanField(default=False)
    published_at = models.DateTimeField(db_index=True)
    caption = models.TextField(blank=True)
    thumb = models.URLField(max_length=1000, blank=True)
    url = models.URLField(max_length=500, blank=True)
    reach = models.PositiveIntegerField(default=0)
    views = models.PositiveIntegerField(default=0)
    likes = models.PositiveIntegerField(default=0)
    comments = models.PositiveIntegerField(default=0)
    shares = models.PositiveIntegerField(default=0)  # Instagram "sends"
    saves = models.PositiveIntegerField(default=0)
    follows = models.PositiveIntegerField(default=0)
    profile_views = models.PositiveIntegerField(default=0)
    watch_ms = models.PositiveIntegerField(default=0)  # average watch time per play (reels)
    skip_rate = models.FloatField(null=True, blank=True)  # % leaving in the first 3 s (reels)
    duration_s = models.PositiveIntegerField(default=0)
    synced = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["account", "ext_id"], name="stat_once")]
        ordering = ["-published_at"]


class DaySnap(models.Model):
    account = models.ForeignKey("channels_.Account", on_delete=models.CASCADE, related_name="days")
    date = models.DateField()
    reach = models.PositiveIntegerField(default=0)
    views = models.PositiveIntegerField(default=0)
    engagement = models.PositiveIntegerField(default=0)
    gained = models.IntegerField(default=0)
    followers = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["account", "date"], name="day_once")]
        ordering = ["date"]


class AiReport(models.Model):
    """One AI analysis run (account-wide for a period, or one post). Runs in the worker; the page polls."""
    account = models.ForeignKey("channels_.Account", on_delete=models.CASCADE, related_name="ai_reports")
    post = models.ForeignKey(PostStat, null=True, blank=True, on_delete=models.SET_NULL)
    days = models.PositiveSmallIntegerField(default=30)
    status = models.CharField(max_length=8, default="pending")  # pending | done | failed
    text = models.TextField(blank=True)
    error = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]


class AlgoNote(models.Model):
    """One dated statement about Instagram's ranking. `when` is YYYY-MM-DD or YYYY-MM (month precision). Added by seed or by the daily model run."""
    when = models.CharField(max_length=10, db_index=True)
    text = models.TextField()
    source = models.URLField(max_length=300, blank=True)
    key = models.CharField(max_length=40, unique=True)
    auto = models.BooleanField(default=False)
    added = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-when", "-id"]
