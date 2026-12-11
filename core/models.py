import datetime as dt
from django.db import models
from .crypto import enc, dec


class Setting(models.Model):
    """Key/value store; secrets (Zernio key, webhook secret) are encrypted at rest."""
    key = models.CharField(max_length=40, primary_key=True)
    value = models.TextField()
    secret = models.BooleanField(default=False)

    @classmethod
    def get(cls, key, default=None):
        s = cls.objects.filter(key=key).first()
        return default if s is None else (dec(s.value) if s.secret else s.value)

    @classmethod
    def put(cls, key, value, secret=False):
        cls.objects.update_or_create(key=key, defaults={"value": enc(value) if secret else value, "secret": secret})


class Behavior(models.Model):
    """Singleton (pk=1): human-like reply settings."""
    debounce_s = models.PositiveIntegerField("صبر برای پایان تایپ کاربر (ثانیه)", default=12)
    delay_min_s = models.PositiveIntegerField("حداقل تأخیر پاسخ (ثانیه)", default=20)
    delay_max_s = models.PositiveIntegerField("حداکثر تأخیر پاسخ (ثانیه)", default=60)
    cps_min = models.FloatField("حداقل سرعت تایپ (حرف بر ثانیه)", default=4.0)
    cps_max = models.FloatField("حداکثر سرعت تایپ (حرف بر ثانیه)", default=8.0)
    gap_min_s = models.PositiveIntegerField("حداقل فاصلهٔ دو ارسال (ثانیه)", default=6)
    gap_max_s = models.PositiveIntegerField("حداکثر فاصلهٔ دو ارسال (ثانیه)", default=25)
    comment_delay_min_s = models.PositiveIntegerField("حداقل تأخیر پاسخ کامنت (ثانیه)", default=60)
    comment_delay_max_s = models.PositiveIntegerField("حداکثر تأخیر پاسخ کامنت (ثانیه)", default=300)
    burst_size = models.PositiveIntegerField("استراحت بعد از چند پاسخ", default=25)
    rest_min_m = models.PositiveIntegerField("حداقل استراحت (دقیقه)", default=10)
    rest_max_m = models.PositiveIntegerField("حداکثر استراحت (دقیقه)", default=25)
    work_start = models.TimeField("شروع ساعت کاری", default=dt.time(9, 0))
    work_end = models.TimeField("پایان ساعت کاری", default=dt.time(23, 30))
    paused = models.BooleanField(default=False)
    pause_until = models.DateTimeField(null=True, blank=True)
    save_before_expiry = models.BooleanField("قبل از بسته‌شدن پنجرهٔ ۲۴ ساعته حتماً ارسال شود", default=True)
    daily_cap = models.PositiveIntegerField("سقف پیام روزانهٔ هر اکانت", default=250)
    wa_daily_cap = models.PositiveIntegerField("سقف پیام روزانهٔ واتس‌اپ", default=150)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]


class Notice(models.Model):
    """Bell notifications. Created by `manage.py notify` (deploys) or later by the central admin panel."""
    KINDS = [("update", "به‌روزرسانی"), ("billing", "پرداخت"), ("info", "اطلاعیه")]
    kind = models.CharField(max_length=8, choices=KINDS, default="info")
    title = models.CharField(max_length=120)
    body = models.TextField(blank=True, max_length=600)
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField(null=True, blank=True)
    read = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created"]
