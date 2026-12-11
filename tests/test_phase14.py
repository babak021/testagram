from django.contrib.auth.models import User
from django.test import TestCase, override_settings


class ForceLogin(TestCase):
    def test_session_cookie_dies_with_browser_and_guard_present(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        h = self.client.get("/").content.decode()
        self.assertIn("pg_t_", h); self.assertIn('fetch("/logout/"', h)       # tab-heartbeat guard ends a restored session
        self.assertFalse(self.client.cookies["sessionid"]["max-age"])           # no persistent cookie

    def test_logout_post_works_and_login_page_is_exempt(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.assertIn(self.client.post("/logout/").status_code, (200, 302))
        self.assertEqual(self.client.get("/").status_code, 302)           # session really gone
        self.assertEqual(self.client.get("/login/").status_code, 200)
