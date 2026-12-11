from django.db import models


class Profile(models.Model):
    """What we know about a customer beyond the chat. Created on first save; a contact without one is simply stage «new»."""
    STAGES = [("new", "جدید"), ("interested", "علاقه‌مند"), ("talking", "در گفتگو"), ("customer", "مشتری"), ("lost", "از دست رفته")]
    contact = models.OneToOneField("automation.Contact", on_delete=models.CASCADE, related_name="profile")
    stage = models.CharField(max_length=10, choices=STAGES, default="new", db_index=True)
    tags = models.JSONField(default=list, blank=True)
    email = models.EmailField(blank=True)
    city = models.CharField(max_length=60, blank=True)
    note = models.TextField(blank=True, max_length=2000)
    follow_at = models.DateField(null=True, blank=True, db_index=True)
    updated = models.DateTimeField(auto_now=True)
