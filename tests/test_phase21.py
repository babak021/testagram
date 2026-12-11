from django.contrib.auth.models import User
from django.test import TestCase
from channels_.models import Account


class StaffLimits(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "", "p")

    def login(self, u):
        self.client.logout(); self.client.login(username=u, password="p")

    def test_new_user_differs_only_by_admins_tab(self):
        self.login("root")
        r = self.client.post("/settings/?tab=admins", {"act": "admin_add", "username": "helper", "password": "Abcdef1!x"})
        h = User.objects.get(username="helper"); self.assertEqual((h.is_superuser, h.is_staff), (False, False))
        self.assertIn("?tab=admins", self.client.get("/settings/").content.decode())
        self.login("helper") if False else self.client.force_login(h)
        page = self.client.get("/settings/?tab=general").content.decode()
        self.assertNotIn("?tab=admins", page)
        self.assertRedirects(self.client.get("/settings/?tab=admins"), "/settings/?tab=general", fetch_redirect_response=False)
        self.client.post("/settings/?tab=general", {"act": "admin_add", "username": "x2", "password": "Abcdef1!x"})
        self.assertFalse(User.objects.filter(username="x2").exists())               # cannot add through a hand-made POST
        self.client.post("/settings/?tab=general", {"act": "admin_del", "pk": self.root.pk})
        self.assertTrue(User.objects.filter(pk=self.root.pk).exists())              # nor delete
        for u in ("/", "/rules/posts/", "/posts/", "/studio/", "/inbox/", "/customers/", "/analytics/", "/whatsapp/", "/telegram/", "/settings/?tab=connect", "/settings/?tab=general"):
            self.assertEqual(self.client.get(u).status_code, 200, u)               # everything else open

    def test_telegram_section_has_no_connect_tab_and_connect_lives_in_settings(self):
        self.client.force_login(self.root)
        h = self.client.get("/telegram/").content.decode()
        self.assertNotIn("tg_token", h); self.assertNotIn("اتصال ربات", h)
        s = self.client.get("/settings/?tab=connect").content.decode()
        self.assertIn("tg_token", s)
