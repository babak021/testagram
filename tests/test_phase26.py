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


class Phase27(TestCase):
    """WA/TG reply = templates or the server model with written instructions; inbox = Instagram only; live unread badges; 2-card settings."""
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")

    def test_channel_reply_form_has_only_mode_and_instructions(self):
        from core.models import Setting
        for url, k in (("/whatsapp/?tab=reply", "wa"), ("/telegram/?tab=reply", "tg")):
            with mock.patch("channels_.whatsapp.status", return_value={"status": "qr"}):
                h = self.client.get(url).content.decode()
            for gone in ('name="provider"', 'name="model"', 'name="key"', "کلید API", "نام مدل"):
                self.assertNotIn(gone, h, (url, gone))
            self.assertIn('name="prompt"', h)
            self.client.post(url.split("?")[0], {"save": "mode", "mode": "ai", "prompt": ""})
            self.assertNotEqual(Setting.get(f"mode_{k}"), "ai")             # AI needs instructions
            self.client.post(url.split("?")[0], {"save": "mode", "mode": "ai", "prompt": "فروشگاه کفش؛ قیمت‌ها از ۵۰۰ هزار"})
            self.assertEqual((Setting.get(f"mode_{k}"), Setting.get(f"ai_{k}_prompt")), ("ai", "فروشگاه کفش؛ قیمت‌ها از ۵۰۰ هزار"))

    def test_ai_reply_uses_server_model_with_instructions_and_history(self):
        from automation import ai
        from automation.models import Contact, Inbound
        from core.models import Setting
        Setting.put("llm_url", "http://gw/v1"); Setting.put("llm_model", "Free"); Setting.put("ai_tg_prompt", "دستور من")
        tg = Account.objects.create(kind="tg", external_id="1", username="b")
        c = Contact.objects.create(account=tg, external_id="9")
        Inbound.objects.create(contact=c, text="سلام", external_id="x1")
        ans = mock.Mock(text='{"choices":[{"message":{"content":"درود"}}]}'); ans.raise_for_status = lambda: None
        ans.json.return_value = {"choices": [{"message": {"content": "درود"}}]}
        with mock.patch("core.llm.requests.post", return_value=ans) as m:
            self.assertEqual(ai.reply("tg", "قیمت؟", c), "درود")
        body = m.call_args.kwargs["json"]
        self.assertEqual(body["model"], "Free"); self.assertTrue(body["messages"][0]["content"].startswith("دستور من"))
        self.assertEqual(body["messages"][-1], {"role": "user", "content": "قیمت؟"})

    def test_inbox_is_instagram_only_with_three_tabs(self):
        h = self.client.get("/inbox/ig/dm/").content.decode()
        for tab in ("دایرکت", "استوری", "کامنت"):
            self.assertIn(tab, h)
        self.assertNotIn("/inbox/wa/", h); self.assertNotIn("/inbox/tg/", h)
        self.assertNotIn('aria-label="پیام‌رسان"', h)
        for u in ("/inbox/wa/dm/", "/inbox/tg/dm/"):
            self.assertEqual(self.client.get(u).status_code, 404)
        self.assertEqual(self.client.get("/telegram/chat/").status_code, 200)

    def test_unread_endpoint_counts_and_drops_after_reading(self):
        from automation.models import Contact, Inbound
        ig = Account.objects.create(kind="ig", external_id="I", username="shop")
        c = Contact.objects.create(account=ig, external_id="u1")
        Inbound.objects.create(contact=c, text="hi", external_id="e1", kind="dm")
        j = self.client.get("/inbox/unread/").json()
        self.assertEqual((j["p"]["ig"], j["g"]["ig_dm"]), (1, 1))
        self.assertIn('data-unread="ig"', self.client.get("/").content.decode())
        self.client.get(f"/inbox/ig/dm/{c.pk}/")
        self.assertEqual(self.client.get("/inbox/unread/").json()["p"]["ig"], 0)
        self.client.logout(); self.assertEqual(self.client.get("/inbox/unread/").status_code, 302)

    def test_settings_tabs_use_two_column_grid(self):
        for tab in ("general", "admins", "connect"):
            with mock.patch("channels_.zernio.reconcile"), mock.patch("channels_.whatsapp.status", return_value={"status": "qr"}), mock.patch("channels_.whatsapp.qr", return_value=None):
                self.assertIn('class="sgrid', self.client.get(f"/settings/?tab={tab}").content.decode(), tab)


class ChannelTemplates(TestCase):
    """WhatsApp/Telegram templates have their own builder; the Instagram campaign builder never sees them."""
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.wa = Account.objects.create(kind="wa", external_id="98912@s.whatsapp.net", username="98912")
        self.tg = Account.objects.create(kind="tg", external_id="1", username="bot")
        self.ig = Account.objects.create(kind="ig", external_id="I", username="shop")

    def test_create_edit_delete_whatsapp_template_without_instagram_builder(self):
        from automation.models import Rule
        with mock.patch("channels_.whatsapp.status", return_value={"status": "open"}):
            h = self.client.get("/whatsapp/?tab=reply").content.decode()
        self.assertIn("/whatsapp/templates/new/", h); self.assertNotIn("/rules/new/", h)
        r = self.client.post("/whatsapp/templates/new/", {"name": "قیمت", "trigger": "dm", "keywords_t": "قیمت", "messages_t": "لیست قیمت", "buttons_t": "سفارش\nسایت | https://x.ir", "active": "on"})
        rule = Rule.objects.get(name="قیمت")
        self.assertEqual((rule.account, rule.keywords, len(rule.buttons)), (self.wa, ["قیمت"], 2))
        self.assertRedirects(r, f"/whatsapp/?tab=reply&saved={rule.pk}", fetch_redirect_response=False)
        self.assertRedirects(self.client.get(f"/rules/{rule.pk}/"), f"/whatsapp/templates/{rule.pk}/", fetch_redirect_response=False)
        self.client.post(f"/whatsapp/templates/{rule.pk}/", {"name": "قیمت۲", "trigger": "welcome", "messages_t": "سلام", "active": "on"})
        rule.refresh_from_db(); self.assertEqual((rule.name, rule.trigger, rule.keywords), ("قیمت۲", "welcome", []))
        self.assertEqual(self.client.get(f"/telegram/templates/{rule.pk}/").status_code, 404)    # a WA template is not reachable as TG
        self.client.post(f"/whatsapp/templates/{rule.pk}/", {"act": "delete"})
        self.assertFalse(Rule.objects.filter(pk=rule.pk).exists())

    def test_validation(self):
        from automation.models import Rule
        self.client.post("/telegram/templates/new/", {"name": "x", "trigger": "dm", "keywords_t": "", "messages_t": "a"})
        self.client.post("/telegram/templates/new/", {"name": "x", "trigger": "welcome", "messages_t": "a", "buttons_t": "b | ftp://x"})
        self.client.post("/telegram/templates/new/", {"name": "x", "trigger": "evil", "messages_t": "a"})
        self.assertFalse(Rule.objects.exists())
        self.client.post("/telegram/templates/new/", {"name": "x", "trigger": "default", "messages_t": "a"})
        self.assertEqual(Rule.objects.get().account, self.tg)

    def test_instagram_builder_and_lists_exclude_channel_templates(self):
        from automation.models import Rule
        Rule.objects.create(account=self.tg, name="tgonly", trigger="dm", keywords=["x"], messages=["m"])
        h = self.client.get("/rules/new/?type=direct").content.decode()
        self.assertNotIn(f'value="{self.tg.pk}"', h); self.assertNotIn(f'value="{self.wa.pk}"', h); self.assertIn(f'value="{self.ig.pk}"', h)
        self.assertNotIn("tgonly", self.client.get("/rules/?type=direct").content.decode())
        r = self.client.post("/rules/new/", {"name": "n", "account": self.tg.pk, "ctype": "direct", "trigger": "dm", "messages_t": "m", "active": "on"})
        self.assertFalse(Rule.objects.filter(name="n").exists())

    def test_channel_template_is_sent_by_the_bot(self):
        from automation.handlers import think
        from automation.models import Contact, Inbound, Outbound, Rule
        Rule.objects.create(account=self.tg, name="t", trigger="dm", keywords=["قیمت"], messages=["لیست"], buttons=[{"title": "سفارش", "payload": "سفارش"}])
        c = Contact.objects.create(account=self.tg, external_id="9", last_inbound=__import__("django.utils.timezone", fromlist=["x"]).now())
        Inbound.objects.create(contact=c, text="قیمت چنده", external_id="x1")
        think({"contact": c.id})
        o = Outbound.objects.get(contact=c); self.assertEqual((o.text, o.extra.get("buttons")[0]["title"]), ("لیست", "سفارش"))


class SettingsOrder(TestCase):
    def test_import_before_export_and_export_full_row(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        h = self.client.get("/settings/?tab=general").content.decode()
        self.assertLess(h.index('value="camp_import"'), h.index('value="camp_export"'))
        self.assertIn('class="g pad sfull" id="bkOut"', h)
