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
        r = self.client.post("/setup/", {"page_name": "فروشگاه سارا", "username": "sara_admin", "password": GOOD,
                                          "password2": GOOD, "logo": SimpleUploadedFile("l.png", PNG, "image/png")})
        self.assertRedirects(r, "/login/", fetch_redirect_response=False)
        self.assertTrue(User.objects.get(username="sara_admin").is_superuser)
        self.assertEqual(Setting.get("page_name"), "فروشگاه سارا")
        self.assertTrue(Setting.get("logo").startswith("/media/brand/"))
        self.assertEqual(self.client.get("/setup/?t=tok123").status_code, 404)  # closed forever
        page = self.client.get("/login/").content.decode()
        self.assertIn("فروشگاه سارا", page)

    def test_rejects_bad_input(self):
        self.client.get("/setup/?t=tok123")
        r = self.client.post("/setup/", {"page_name": "x", "username": "سارا", "password": "weak", "password2": "weak2",
                                          "logo": SimpleUploadedFile("l.png", b"<script>", "image/png")})
        self.assertEqual(r.status_code, 200)
        f = r.context["f"]
        self.assertIn("username", f.errors)
        self.assertIn("password", f.errors)
        self.assertIn("logo", f.errors)
        self.assertFalse(User.objects.exists())
