from django.db import models


class ReadMark(models.Model):
    """When the operator last opened a conversation, per tab (direct / story / comment). Unread = newer inbound message than this."""
    contact = models.ForeignKey("automation.Contact", on_delete=models.CASCADE, related_name="read_marks")
    tab = models.CharField(max_length=8)
    at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["contact", "tab"], name="readmark_once")]


class WaMsg(models.Model):
    """Exact mirror of the WhatsApp chat (both directions, incl. messages typed on the phone). Unique per WhatsApp message id."""
    contact = models.ForeignKey("automation.Contact", on_delete=models.CASCADE, related_name="wamsgs")
    wa_id = models.CharField(max_length=64, unique=True)
    mine = models.BooleanField(default=False)
    kind = models.CharField(max_length=8, default="text")
    text = models.TextField(blank=True)
    at = models.DateTimeField(db_index=True)
    status = models.PositiveSmallIntegerField(default=0)  # own messages: 1 sent, 2 delivered, 3 read
    via = models.CharField(max_length=8, blank=True)  # own messages: bot | manual | phone
    edited = models.BooleanField(default=False)
    deleted = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["contact", "at"])]
        ordering = ["at", "id"]
