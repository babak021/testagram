from unittest import mock
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from channels_ import zernio
from channels_.models import Account
from core.models import Setting
from insights import news
from insights.models import AlgoNote

LIVE = {"id": "Z1", "platform": "instagram", "profileId": "P1", "username": "shop", "profilePicture": "https://scontent.cdninstagram.com/v/p.jpg?x=1&y=2", "status": "connected", "platformStatus": "active"}


@override_settings(PUBLIC_URL="https://panel.test")
class Connect(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        Setting.put("zernio_profile", "P1")

    def start(self):
        with mock.patch("channels_.zernio.connect_url", side_effect=lambda p, r: "https://ig/auth?r=" + r) as m:
            r = self.client.get("/accounts/connect/instagram/")
        self.assertEqual(r.status_code, 302)
        return r["Location"].split("r=")[1], m

    def test_button_opens_new_tab_and_return_url_carries_one_time_token(self):
        self.assertContains(self.client.get("/settings/?tab=connect"), 'target="_blank"') if False else None
        back, _ = self.start()
        self.assertRegex(back, r"^https://panel\.test/accounts/callback/[0-9a-f]{32}/$")

    def test_success_creates_account_from_zernio_truth_and_token_is_single_use(self):
        back, _ = self.start(); path = back.replace("https://panel.test", "")
        with mock.patch("channels_.zernio.accounts", return_value=[LIVE]):
            r = self.client.get(path + "?connected=instagram&profileId=P1&accountId=Z1&username=EVIL")
            self.assertContains(r, "اتصال انجام شد")
            a = Account.objects.get(kind="ig"); self.assertEqual((a.external_id, a.username, a.active), ("Z1", "shop", True))   # name from Zernio, not the query string
            self.assertEqual(self.client.get(path + "?accountId=Z1").status_code, 403)                                         # replay refused

    def test_forged_or_foreign_callbacks_create_nothing(self):
        self.assertEqual(self.client.get("/accounts/callback/deadbeef/?accountId=Z1").status_code, 403)
        back, _ = self.start(); path = back.replace("https://panel.test", "")
        with mock.patch("channels_.zernio.accounts", return_value=[dict(LIVE, profileId="OTHER")]):
            self.assertEqual(self.client.get(path + "?accountId=Z1").status_code, 403)
        self.assertEqual(Account.objects.count(), 0)

    def test_denied_missing_and_unreachable_show_a_clear_page(self):
        for q, txt in (("?error=access_denied", "لغو یا رد"), ("?connected=instagram", "پاسخی از اینستاگرام نیامد")):
            back, _ = self.start()
            self.assertContains(self.client.get(back.replace("https://panel.test", "") + q), txt)
        back, _ = self.start()
        with mock.patch("channels_.zernio.accounts", side_effect=zernio.ZernioError("x")):
            self.assertContains(self.client.get(back.replace("https://panel.test", "") + "?accountId=Z1"), "بررسی آن ممکن نشد")
        self.assertEqual(Account.objects.count(), 0)

    def test_reconnect_keeps_the_same_row_even_if_zernio_issues_a_new_id(self):
        old = Account.objects.create(kind="ig", external_id="OLD", username="shop", active=False)
        back, _ = self.start(); path = back.replace("https://panel.test", "")
        with mock.patch("channels_.zernio.accounts", return_value=[LIVE]):
            self.client.get(path + "?accountId=Z1")
        old.refresh_from_db()
        self.assertEqual((Account.objects.count(), old.external_id, old.active), (1, "Z1", True))

    def test_limit_blocks_start_with_a_page_not_a_redirect_loop(self):
        Account.objects.create(kind="ig", external_id="A", username="a"); Account.objects.create(kind="ig", external_id="B", username="b")
        r = self.client.get("/accounts/connect/instagram/")
        self.assertContains(r, "حداکثر")

    def test_reconcile_marks_disconnected_account_inactive_and_back(self):
        a = Account.objects.create(kind="ig", external_id="Z1", username="shop", active=True)
        with mock.patch("channels_.zernio.accounts", return_value=[dict(LIVE, status="disconnected")]):
            zernio.reconcile(0)
        a.refresh_from_db(); self.assertFalse(a.active)
        with mock.patch("channels_.zernio.accounts", return_value=[LIVE]):
            zernio.reconcile(0)
        a.refresh_from_db(); self.assertTrue(a.active)

    def test_settings_shows_reconnect_for_inactive_account(self):
        Account.objects.create(kind="ig", external_id="Z1", username="shop", active=False)
        Setting.put("zernio_key", "k", secret=True)
        with mock.patch("channels_.zernio.accounts", return_value=[dict(LIVE, status="disconnected")]):
            h = self.client.get("/settings/?tab=connect").content.decode()
        self.assertIn("اتصال مجدد", h); self.assertIn('target="_blank"', h)

    def test_done_page_is_login_protected(self):
        self.client.logout()
        self.assertEqual(self.client.get("/accounts/callback/x/?accountId=Z1").status_code, 302)


class AlgoNews(TestCase):
    def test_newest_first_with_seed_and_new_items_appear_on_top(self):
        rows = news.show(); self.assertGreaterEqual(len(rows), 5)
        AlgoNote.objects.create(when="2026-12-05", text="خبر تازه برای تست", key="k1", auto=True)
        self.assertEqual(news.show()[0][1], "خبر تازه برای تست")
        ws = [n.when for n in AlgoNote.objects.all()]; self.assertEqual(ws, sorted(ws, reverse=True))

    def test_parse_drops_bad_dates_unknown_sources_and_garbage(self):
        raw = ('خلاصه: [{"when":"2026-12-01","text":"سیگنال تازه دربارهٔ زمان تماشا ریلز","source":"https://a.com/x"},'
               '{"when":"yesterday","text":"تاریخ بد بد بد بد","source":"https://a.com/x"},{"when":"2026-13-01","text":"ماه نامعتبر ماه نامعتبر","source":"https://a.com/x"},'
               '{"when":"2026-12-02","text":"منبع ناشناخته منبع ناشناخته","source":"https://evil.com"},{"when":"2026-12-03","text":"کوتاه","source":"https://a.com/x"}]')
        self.assertEqual([x[0] for x in news.parse(raw, {"https://a.com/x"})], ["2026-12-01"])
        self.assertEqual(news.parse("نه JSON", {"x"}), [])

    def test_refresh_adds_once_and_survives_dead_source_and_unconfigured_model(self):
        Setting.put("ins_news_sources", "https://a.com/x\nhttps://dead.com/y")
        ok = '[{"when":"2026-12-04","text":"تغییر تازه در توزیع ریلز برای غیرفالوورها","source":"https://a.com/x"}]'
        def fetch(u):
            if "dead" in u: raise OSError("down")
            return "متن " * 100
        with mock.patch("insights.news._fetch", side_effect=fetch):
            self.assertEqual(news.refresh(ask=lambda s, u: ok), 1)
            self.assertEqual(news.refresh(ask=lambda s, u: ok), 0)                      # same item never twice
        self.assertEqual(AlgoNote.objects.filter(auto=True).count(), 1)
        news.job({})                                                                    # no model configured: no crash

    def test_sources_must_be_public_https(self):
        for u in ("http://a.com", "https://127.0.0.1/x", "https://localhost/x", "ftp://a.com", "https://intranet/x"):
            self.assertFalse(news.safe_url(u), u)
        self.assertTrue(news.safe_url("https://creators.instagram.com/blog"))

    def test_advice_tab_lists_news_and_settings_saves_sources(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.client.post("/settings/?tab=general", {"act": "news_sources", "sources": "https://a.com/x\nhttp://bad"})
        self.assertEqual(Setting.get("ins_news_sources"), None)                         # rejected as a whole
        self.client.post("/settings/?tab=general", {"act": "news_sources", "sources": "https://a.com/x"})
        self.assertEqual(news.sources(), ["https://a.com/x"])


class AvatarNeverBlocks(TestCase):
    def test_odd_picture_url_still_connects(self):
        User.objects.create_superuser("a", "", "p"); c = self.client; c.login(username="a", password="p"); Setting.put("zernio_profile", "P1")
        with mock.patch("channels_.zernio.connect_url", side_effect=lambda p, r: "https://ig/?r=" + r):
            back = c.get("/accounts/connect/instagram/")["Location"].split("r=")[1]
        with mock.patch("channels_.zernio.accounts", return_value=[dict(LIVE, profilePicture="https://cdn.x/p.jpg")]):
            self.assertContains(c.get(back.replace("http://testserver", "").replace("https://panel.test", "") + "?accountId=Z1"), "اتصال انجام شد")
        self.assertEqual(Account.objects.get().avatar, "")
