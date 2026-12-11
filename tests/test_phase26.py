"""Hidden provider: settings shows only a connect button (no API key field, no provider name); WhatsApp QR re-link."""
from unittest import mock
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from channels_.models import Account


class HiddenProvider(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")

    def page(self, wa=None):
        with mock.patch("channels_.zernio.reconcile"), mock.patch("channels_.whatsapp.status", return_value=wa or {"status": "qr"}), \
             mock.patch("channels_.whatsapp.qr", return_value=None):
            return self.client.get("/settings/?tab=connect").content.decode()

    def test_no_key_form_and_no_provider_name_even_without_key(self):
        html = self.page()
        self.assertIn("/accounts/connect/instagram/", html)
        for bad in ("zernio", "Zernio", "زرنیو", 'name="key"', "API"):
            self.assertNotIn(bad, html)

    def test_posting_a_key_is_ignored(self):
        from core.models import Setting
        self.client.post("/settings/?tab=connect", {"act": "zernio_key", "key": "sk_evil"})
        self.assertEqual(Setting.get("zernio_key"), None)

    def test_missing_key_page_does_not_name_provider(self):
        html = self.client.get("/accounts/connect/instagram/").content.decode()
        self.assertNotIn("زرنیو", html)

    def test_wa_qr_marks_account_inactive_and_reconnect_is_post_only(self):
        Account.objects.create(kind="wa", external_id="98912@s.whatsapp.net", username="98912", active=True)
        with mock.patch("channels_.whatsapp.status", return_value={"status": "qr"}), mock.patch("channels_.whatsapp.qr", return_value="data:image/png;base64,AA"):
            html = self.client.get("/accounts/wa/status/").content.decode()
        self.assertFalse(Account.objects.get(kind="wa").active)
        self.assertIn("data:image/png;base64,AA", html)
        self.assertEqual(self.client.get("/whatsapp/reconnect/").status_code, 405)
        with mock.patch("channels_.whatsapp.reconnect") as m:
            self.client.post("/whatsapp/reconnect/", {"next": "/settings/?tab=connect"})
        m.assert_called_once()


class StudioAI(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")

    def post(self, url, body):
        import json
        return self.client.post(url, json.dumps(body), content_type="application/json")

    def test_ops_are_whitelisted_and_clamped(self):
        from core.studio_ai import clean_ops
        ops = clean_ops([{"op": "aspect", "v": "9:16"}, {"op": "aspect", "v": "16:9"}, {"op": "adjust", "b": 9, "c": "x"},
                         {"op": "sub", "s": -5, "e": 2, "t": "سلام"}, {"op": "sub", "s": 3, "e": 1, "t": "bad"}, {"op": "eval", "js": "alert(1)"},
                         {"op": "trim", "clip": 5, "s": 0, "e": 3}, {"op": "trim", "clip": True, "s": 0, "e": 3}, {"op": "trim", "clip": 0, "s": 1, "e": 99},
                         {"op": "sub_style", "color": "red;x", "pos": "middle"}, "junk"], [10.0])
        self.assertEqual(ops, [{"op": "aspect", "v": "9:16"}, {"op": "adjust", "b": 1.4}, {"op": "sub", "s": 0, "e": 2, "t": "سلام"},
                               {"op": "trim", "clip": 0, "s": 1, "e": 10.0}, {"op": "sub_style", "pos": "middle"}])

    def test_endpoints_need_login_post_and_a_model(self):
        self.assertEqual(self.client.get("/studio/ai/edit/").status_code, 405)
        r = self.post("/studio/ai/edit/", {"prompt": "x", "clips": [5]})
        self.assertEqual(r.status_code, 503)
        self.client.logout()
        self.assertEqual(self.post("/studio/ai/edit/", {"prompt": "x", "clips": [5]}).status_code, 302)

    def test_edit_calls_model_and_returns_clean_ops_with_daily_cap(self):
        from core import studio_ai
        from core.models import Setting
        Setting.put("studio_ai_url", "http://gw/v1"); Setting.put("studio_ai_model", "Free")
        ans = mock.Mock(status_code=200); ans.raise_for_status = lambda: None
        ans.json.return_value = {"choices": [{"message": {"content": 'ok {"ops":[{"op":"look","v":"warm"},{"op":"rm"}],"note":"گرم شد"}'}}]}
        with mock.patch.object(studio_ai, "caps", return_value={"edit": True, "image": False, "video": False}), \
             mock.patch("core.studio_ai.requests.post", return_value=ans) as m, mock.patch.dict(studio_ai.DAILY, {"edit": 1}):
            r = self.post("/studio/ai/edit/", {"prompt": "گرمش کن", "clips": [5, "x", True, 9999]})
            self.assertEqual(r.json(), {"ops": [{"op": "look", "v": "warm"}], "note": "گرم شد"})
            self.assertIn('"clips_seconds": [5]', m.call_args.kwargs["json"]["messages"][1]["content"])
            self.assertEqual(self.post("/studio/ai/edit/", {"prompt": "x", "clips": [5]}).status_code, 429)

    def test_editor_shows_assistant_only_with_model(self):
        from core import studio_ai
        self.assertNotIn('id="ai"', self.client.get("/studio/").content.decode())
        with mock.patch.object(studio_ai, "caps", return_value={"edit": True, "image": False, "video": False}):
            self.assertIn('id="ai"', self.client.get("/studio/").content.decode())

    def test_wa_page_has_no_settings_hint(self):
        from django.template.loader import get_template
        self.assertNotIn("تنظیمات ← اتصال", get_template("inbox.html").template.source)
