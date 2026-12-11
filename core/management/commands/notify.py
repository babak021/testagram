from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from core.models import Notice, Setting


class Command(BaseCommand):
    help = "notify --kind update|billing|info --title T [--body B] [--days N]  |  notify --billing-due YYYY-MM-DD"

    def add_arguments(self, p):
        p.add_argument("--kind", default="info")
        p.add_argument("--title")
        p.add_argument("--body", default="")
        p.add_argument("--days", type=int, default=30, help="auto-expire after N days")
        p.add_argument("--billing-due", help="monthly payment due date (gregorian); bell warns 7 days before")

    def handle(self, *a, **o):
        if o["billing_due"]:
            Setting.put("billing_due", o["billing_due"])
            self.stdout.write("billing_due set")
        if o["title"]:
            Notice.objects.create(kind=o["kind"], title=o["title"][:120], body=o["body"][:600], expires=timezone.now() + timedelta(days=o["days"]))
            self.stdout.write("notice created")
