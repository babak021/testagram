from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation.models import Contact, Inbound
from channels_.models import Account
from crm.models import Profile


class DashTiles(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="IG", username="shop")

    def test_customers_tile_after_inbox_with_live_numbers(self):
        h = self.client.get("/").content.decode()
        self.assertLess(h.index("/inbox/"), h.index('href="/customers/"'))
        self.assertIn("هنوز مشتری‌ای نیست", h)
        c = Contact.objects.create(account=self.ig, external_id="a", name="x", last_inbound=timezone.now())
        Inbound.objects.create(contact=c, kind="dm", text="s", external_id="e1")
        self.assertIn("۱ مشتری", self.client.get("/").content.decode())
        Profile.objects.create(contact=c, follow_at=timezone.localdate())
        self.assertIn("۱ پیگیری امروز", self.client.get("/").content.decode())

    def test_menu_order_matches_dashboard_tiles(self):
        h = self.client.get("/").content.decode()
        order = [h.index(f'href="{u}"', h.index("dtiles")) for u in ("/rules/posts/", "/posts/", "/studio/", "/inbox/", "/customers/", "/analytics/", "/whatsapp/", "/telegram/", "/settings/")]
        self.assertEqual(order, sorted(order))
