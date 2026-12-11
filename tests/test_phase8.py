from django.contrib.auth.models import User
from django.test import TestCase
from automation.models import Rule
from channels_.models import Account


class NoEventPicker(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")

    def test_event_label_and_visible_select_gone(self):
        h = self.client.get("/rules/new/").content.decode()
        self.assertNotIn(">رویداد<", h)
        i = h.index('name="trigger"')
        self.assertIn("<div hidden>", h[i - 200:i])

    def test_old_campaign_keeps_its_event(self):
        r = Rule.objects.create(account=self.ig, name="m", trigger="story_mention", messages=["x"])
        h = self.client.get(f"/rules/{r.pk}/").content.decode()
        self.assertRegex(h, r'<option value="story_mention" selected')

    def test_load_button_sits_in_account_row(self):
        h = self.client.get("/rules/new/").content.decode()
        row = h[h.index('class="accrow"'):]
        self.assertLess(row.index('id="pickLoad"'), row.index('id="picker"'))
        self.assertEqual(h.count('id="pickLoad"'), 1)

    def test_four_tab_menu_everywhere(self):
        Rule.objects.create(account=self.ig, name="m", trigger="comment", messages=["x"])
        want = ["پست‌ها", "پست‌های کمپین‌دار", "ایجاد کمپین", "تنظیمات"]
        for u in ("/rules/", "/rules/posts/", "/rules/new/", "/behavior/"):
            h = self.client.get(u).content.decode()
            nav = h[h.index('camp-sec'):]
            nav = nav[:nav.index("</nav>")]
            self.assertEqual([w for w in want if f"<span>{w}</span>" in nav], want, u)
        self.assertEqual(nav.count("<a "), 4)
        self.assertNotIn("+ ساخت کمپین", self.client.get("/rules/").content.decode())

    def test_back_button_only_on_sub_pages(self):
        Account.objects.create(kind="tg", external_id="T", username="bot")
        def top(u):
            r = self.client.get(u, follow=True)
            h = r.content.decode()
            self.assertIn('class="top"', h, (u, r.status_code, r.redirect_chain))
            return h[h.index('class="top"'):][:400]
        for u in ("/", "/rules/", "/rules/posts/", "/behavior/", "/posts/", "/whatsapp/", "/telegram/", "/settings/", "/queue/", "/analytics/", "/accounts/"):
            self.assertNotIn('class="btn sm back"', top(u), u)
        for u in ("/rules/new/", "/posts/new/"):
            self.assertIn('class="btn sm back"', top(u), u)

    def test_new_campaign_form_starts_empty_and_is_not_cached(self):
        Rule.objects.create(account=self.ig, name="قدیمی", trigger="comment", media_id="MEDIA_OLD_77", keywords=["کلمه‌قدیم"],
                            messages=["متن قدیمی"], buttons=[{"title": "دکمهٔ قدیمی", "url": "https://old.example"}], require_follow=True)
        r = self.client.get("/rules/new/?type=post")
        h = r.content.decode()
        for old in ("قدیمی", "کلمه‌قدیم", "old.example", "MEDIA_OLD_77"):
            self.assertNotIn(old, h, old)
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn('autocomplete="off"', h)

    def test_no_empty_banner_and_no_rest_bypass(self):
        self.assertNotIn("ساخت اولین کمپین", self.client.get("/rules/?type=post").content.decode())
        self.assertNotIn("در حال انقضا در استراحت", self.client.get("/queue/").content.decode())
        from core.models import Behavior
        self.assertFalse(hasattr(Behavior.load(), "rest_urgent_bypass"))

    def test_rest_sends_only_manual(self):
        from datetime import timedelta
        from django.utils import timezone
        from automation.handlers import pace
        from automation.models import Contact, Outbound
        ig = Account.objects.create(kind="ig", external_id="Z", username="z", rest_until=timezone.now() + timedelta(hours=1))
        c = Contact.objects.create(account=ig, external_id="u", conversation_id="cv", last_inbound=timezone.now())
        o = Outbound.objects.create(contact=c, text="x", action="dm", status="pending", due_at=timezone.now() - timedelta(minutes=1), deadline=timezone.now() + timedelta(minutes=5))
        from unittest import mock
        with mock.patch("automation.handlers._send") as sd:
            pace({})
        sd.assert_not_called()
        o.refresh_from_db()
        self.assertEqual(o.status, "pending")

    def test_off_hours_and_away_gone_and_always_hold(self):
        h = self.client.get("/queue/").content.decode()
        self.assertNotIn("خارج از ساعت کاری", h)
        self.assertNotIn("متن پیام غیبت", h)
        from core.models import Behavior
        b = Behavior.load()
        self.assertFalse(hasattr(b, "off_hours") or hasattr(b, "away_text"))

    def test_defaults_are_sane_human_numbers(self):
        from core.models import Behavior
        b = Behavior()
        self.assertTrue(10 <= b.delay_min_s < b.delay_max_s <= 120)
        self.assertTrue(30 <= b.comment_delay_min_s < b.comment_delay_max_s <= 600)
        self.assertTrue(3 <= b.gap_min_s < b.gap_max_s <= 60)
        self.assertTrue(2 <= b.cps_min < b.cps_max <= 12)
        self.assertTrue(10 <= b.burst_size <= 40 and 5 <= b.rest_min_m < b.rest_max_m <= 60)
        self.assertTrue(b.daily_cap <= 300 and b.wa_daily_cap <= 200)

    def test_save_button_under_header_and_wa_cap_on_whatsapp_page(self):
        h = self.client.get("/behavior/").content.decode()
        top = h[h.index('class="top"'):h.index('<form')]
        self.assertNotIn("ذخیرهٔ تنظیمات", top)
        self.assertIn("ذخیرهٔ تنظیمات", h)
        self.assertEqual(h.count("<span>از</span>"), 6)       # every range, work hours included, reads «از … تا …»
        self.assertEqual(h.count("<span>تا</span>"), 6)
        self.assertIn('name="work_start"', h)
        self.assertIn('name="work_end"', h)
        self.assertNotIn("سقف روزانهٔ واتس", self.client.get("/queue/").content.decode())
        Account.objects.create(kind="wa", external_id="W", username="w")
        page = self.client.get("/whatsapp/?tab=reply").content.decode()
        self.assertNotIn("wa_daily_cap", page); self.assertNotIn("سقف پیام روزانه", page)       # removed from the WhatsApp page
        from core.models import Behavior
        before = Behavior.load().wa_daily_cap
        self.client.post("/whatsapp/", {"save": "wa_cap", "wa_daily_cap": "90"})                 # an old form post changes nothing
        self.assertEqual(Behavior.load().wa_daily_cap, before)

    def test_daily_cap_limited_by_zernio_allowance(self):
        from core.models import Behavior
        b = Behavior.load()
        d = {f: getattr(b, f) for f in ("debounce_s", "delay_min_s", "delay_max_s", "cps_min", "cps_max", "gap_min_s", "gap_max_s", "comment_delay_min_s",
                                        "comment_delay_max_s", "burst_size", "rest_min_m", "rest_max_m")}
        d.update(work_start="09:00", work_end="23:00", daily_cap=331)
        r = self.client.post("/behavior/", d)
        self.assertEqual(r.status_code, 200)                 # rejected, form re-shown with the error
        self.assertContains(r, "سقف روزانه باید بین")
        b.refresh_from_db()
        self.assertNotEqual(b.daily_cap, 331)
        d["daily_cap"] = 330
        self.assertEqual(self.client.post("/behavior/", d).status_code, 302)
        b.refresh_from_db()
        self.assertEqual(b.daily_cap, 330)

    def test_instagram_accounts_share_one_ceiling_even_if_old_cap_is_larger(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone
        from automation.handlers import pace, ZERNIO_DAILY_MAX
        from automation.models import Contact, Outbound
        from core.models import Behavior
        Behavior.objects.filter(pk=1).update(daily_cap=400)          # old stored value above the real ceiling
        now = timezone.now()
        a = Account.objects.create(kind="ig", external_id="A1", username="a1")
        b2 = Account.objects.create(kind="ig", external_id="A2", username="a2")
        ca = Contact.objects.create(account=a, external_id="u1", conversation_id="c1", last_inbound=now)
        cb = Contact.objects.create(account=b2, external_id="u2", conversation_id="c2", last_inbound=now)
        Outbound.objects.bulk_create([Outbound(contact=ca, text="x", action="dm", status="sent", sent_at=now, due_at=now) for _ in range(ZERNIO_DAILY_MAX)])
        Outbound.objects.create(contact=cb, text="y", action="dm", status="pending", due_at=now - timedelta(minutes=1), deadline=now + timedelta(hours=2))
        with mock.patch("automation.handlers._send") as sd:
            pace({})
        sd.assert_not_called()                                         # a2 is blocked by a1's sends: one team-wide ceiling

    def test_three_settings_cards_equal_by_css(self):
        css = open("static/css/app.css", encoding="utf8").read()
        self.assertIn("align-items:stretch;grid-template-columns:repeat(3,minmax(0,1fr))", css)
        h = self.client.get("/behavior/").content.decode()
        self.assertEqual(h.count('<section class="g pad">'), 2)       # two cards, not three
        self.assertNotIn("۳۳۰", h)                                     # the Zernio-allowance note is gone from the page
        self.assertIn("grid-template-columns:repeat(2,minmax(0,1fr))", css)
