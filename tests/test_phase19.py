from unittest import mock
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from channels_.models import Account


class ConnIcons(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")

    def kinds(self):
        h = self.client.get("/").content.decode()
        return {k: ("pico %s on" % k in h) for k in ("ig", "wa", "tg")}

    def test_icons_follow_account_state(self):
        self.assertEqual(self.kinds(), {"ig": False, "wa": False, "tg": False})
        ig = Account.objects.create(kind="ig", external_id="1", username="shop")
        self.assertTrue(self.kinds()["ig"])
        ig.active = False; ig.save()
        self.assertFalse(self.kinds()["ig"])          # disconnected -> dark again
        ig.active = True; ig.save()
        self.assertTrue(self.kinds()["ig"])           # reconnected -> brand colour

    def test_poll_endpoint_uses_live_whatsapp_state(self):
        Account.objects.create(kind="wa", external_id="9@s", username="9")
        with mock.patch("channels_.whatsapp.status", return_value={"status": "open"}):
            self.assertTrue(self.client.get("/accounts/conn/").json()["c"]["wa"])
        cache.clear()
        with mock.patch("channels_.whatsapp.status", return_value={"status": "qr"}):
            self.assertFalse(self.client.get("/accounts/conn/").json()["c"]["wa"])
        cache.clear()
        with mock.patch("channels_.whatsapp.status", side_effect=OSError):
            self.assertFalse(self.client.get("/accounts/conn/").json()["c"]["wa"])

    def test_endpoint_needs_login(self):
        self.client.logout()
        self.assertEqual(self.client.get("/accounts/conn/").status_code, 302)
