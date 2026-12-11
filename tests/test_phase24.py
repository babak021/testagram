from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase
from channels_.models import Account


class WaRepair(TestCase):
    def test_repaired_phone_number_updates_the_account(self):
        User.objects.create_superuser("r", "", "p"); self.client.login(username="r", password="p")
        Account.objects.create(kind="wa", external_id="111@s.whatsapp.net", username="111", active=False)
        with mock.patch("core.views.whatsapp.status", return_value={"status": "open", "me": "222:5@s.whatsapp.net"}):
            self.assertEqual(self.client.get("/accounts/wa/status/").status_code, 200)
        a = Account.objects.get(kind="wa")
        self.assertEqual((a.external_id, a.username, a.active), ("222:5@s.whatsapp.net", "222", True))
