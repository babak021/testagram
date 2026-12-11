from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from core import setup as S
from core.models import Setting

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
GOOD = "Abcdef1!"


import tempfile


@override_settings(SETUP_TOKEN="tok123", MEDIA_ROOT=tempfile.mkdtemp())
class Setup(TestCase):
    def test_dashboard_requires_login_and_browser_session(self):
        User.objects.create_user(username="admin", password=GOOD)
        self.assertRedirects(self.client.get("/"), "/login/?next=/", fetch_redirect_response=False)
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)

    def setUp(self):
        S._done = False

    def tearDown(self):
        S._done = False

    def test_redirects_to_setup_until_user_exists(self):
        self.assertRedirects(self.client.get("/"), "/setup/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/login/"), "/setup/", fetch_redirect_response=False)

    def test_token_required(self):
        self.assertEqual(self.client.get("/setup/").status_code, 403)
        self.assertEqual(self.client.get("/setup/?t=wrong").status_code, 403)
        self.assertEqual(self.client.get("/setup/?t=tok123").status_code, 200)

    def test_password_rules(self):
        for bad in ["Abc1!", "abcdefg1!", "ABCDEFG1!", "Abcdefgh!", "Abcdefg12", "Abcdef 1!", "Abcdéf1!x"]:
            self.assertTrue(S.password_problems(bad), bad)
        self.assertEqual(S.password_problems(GOOD), [])

    def test_full_setup_then_login(self):
        self.client.get("/setup/?t=tok123")
        r = self.client.post("/setup/", {"username": "sara_admin", "password": GOOD, "password2": GOOD})
        self.assertRedirects(r, "/login/", fetch_redirect_response=False)
        self.assertTrue(User.objects.get(username="sara_admin").is_superuser)
        self.assertFalse(Setting.get("page_name"))   # the name comes from the connected account, never from setup
        self.assertEqual(self.client.get("/setup/?t=tok123").status_code, 404)  # closed forever
        from channels_.models import Account
        Account.objects.create(kind="ig", external_id="1", username="sara.shop", avatar="https://x.test/a.jpg")
        page = self.client.get("/login/").content.decode()
        self.assertIn("sara.shop", page); self.assertIn("https://x.test/a.jpg", page)
        self.assertNotIn("phone", self.client.get("/login/").content.decode().lower().replace("telephone", ""))

    def test_rejects_bad_input(self):
        self.client.get("/setup/?t=tok123")
        r = self.client.post("/setup/", {"username": "سارا", "password": "weak", "password2": "weak2"})
        self.assertEqual(r.status_code, 200)
        f = r.context["f"]
        self.assertIn("username", f.errors)
        self.assertIn("password", f.errors)
        self.assertEqual(set(f.fields), {"username", "password", "password2"})
        self.assertFalse(User.objects.exists())


class PageNameFollowsAccount(TestCase):
    def test_rename_and_new_picture_sync_from_zernio(self):
        from unittest import mock
        from django.core.cache import cache
        from channels_.models import Account
        from channels_ import zernio
        Account.objects.create(kind="ig", external_id="z1", username="old.name", avatar="")
        cache.delete("zernio_conn")
        with mock.patch("channels_.zernio.accounts", return_value=[{"id": "z1", "platform": "instagram", "username": "new.name", "profilePicture": "https://cdn.test/p.jpg"}]):
            zernio.reconcile()
        a = Account.objects.get(external_id="z1")
        self.assertEqual((a.username, a.avatar), ("new.name", "https://cdn.test/p.jpg"))
        cache.delete("zernio_conn")
