from django.db import models
from django.core.exceptions import ValidationError
from core.crypto import enc, dec

LIMITS = {"ig": 2, "wa": 1, "tg": 1}


class Account(models.Model):
    KINDS = [("ig", "اینستاگرام"), ("wa", "واتس‌اپ"), ("tg", "تلگرام")]
    kind = models.CharField(max_length=2, choices=KINDS)
    external_id = models.CharField(max_length=64)  # zernio accountId | wa jid | tg bot id
    username = models.CharField(max_length=120, blank=True)
    avatar = models.URLField(max_length=500, blank=True)
    secret = models.TextField(blank=True)  # encrypted bot token (tg)
    active = models.BooleanField(default=True)
    last_send_at = models.DateTimeField(null=True, blank=True)
    sent_since_rest = models.PositiveIntegerField(default=0)
    rest_until = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "external_id"], name="account_once")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.username or self.external_id}"

    def set_token(self, t):
        self.secret = enc(t)

    def token(self):
        return dec(self.secret)

    def clean(self):
        if Account.objects.filter(kind=self.kind).exclude(pk=self.pk).count() >= LIMITS[self.kind]:
            raise ValidationError(f"حداکثر {LIMITS[self.kind]} اکانت {self.get_kind_display()} مجاز است")
