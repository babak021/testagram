from datetime import time, timedelta
from random import Random
from unittest import mock
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from automation import engine, humanize
from automation.handlers import pace, think, on_event
from automation.models import Contact, Inbound, Outbound, Rule
from channels_.models import Account
from core.models import Behavior, Setting
from jobs.models import Job, enqueue
from jobs.worker import Retry, handler, run_once


class Limits(TestCase):
    def test_account_limits(self):
        for i in range(2):
            Account.objects.create(kind="ig", external_id=f"a{i}")
        with self.assertRaises(ValidationError):
            Account(kind="ig", external_id="a3").full_clean()
        Account.objects.create(kind="wa", external_id="w1")
        with self.assertRaises(ValidationError):
            Account(kind="wa", external_id="w2").full_clean()
        with self.assertRaises(IntegrityError):
            Account.objects.create(kind="wa", external_id="w1")

    def test_secret_encrypted(self):
        Setting.put("k", "sk_live", secret=True)
        self.assertNotIn("sk_live", Setting.objects.get(key="k").value)
        self.assertEqual(Setting.get("k"), "sk_live")


@handler("t_ok")
def _ok(p): pass


@handler("t_bad")
def _bad(p): raise ValueError("x")


@handler("t_retry")
def _retry(p): raise Retry(30)


class Jobs(TestCase):
    def test_run_and_fail(self):
        enqueue("t_ok", {}); enqueue("t_bad", {}); enqueue("t_retry", {})
        for _ in range(3):
            run_once()
        self.assertEqual(Job.objects.get(kind="t_ok").status, "done")
        bad = Job.objects.get(kind="t_bad")
        self.assertEqual((bad.status, bad.attempts), ("queued", 1))
        r = Job.objects.get(kind="t_retry")
        self.assertEqual(r.attempts, 0)
        self.assertGreater(r.run_at, timezone.now() + timedelta(seconds=20))


class Engine(TestCase):
    def R(self, **kw):
        d = dict(active=True, trigger="dm", match="contains", keywords=[], exclude=[], media_id="")
        d.update(kw)
        return Rule(**d)

    def test_norm(self):
        self.assertEqual(engine.norm("قيمت ۱۲"), "قیمت 12")
        self.assertEqual(engine.norm("می\u200cخواهم"), "میخواهم")

    def test_match_modes(self):
        self.assertFalse(engine.matches(self.R(match="word", keywords=["قیمت"]), "قیمتش؟"))
        self.assertTrue(engine.matches(self.R(match="contains", keywords=["قیمت"]), "قیمتش؟"))
        self.assertTrue(engine.matches(self.R(match="exact", keywords=["قیمت"]), " قیمت "))
        self.assertFalse(engine.matches(self.R(keywords=["قیمت"], exclude=["رایگان"]), "قیمت رایگان"))

    def test_pick(self):
        allp, onep, d = self.R(trigger="comment", keywords=["لینک"]), self.R(trigger="comment", keywords=["لینک"], media_id="M1"), self.R(trigger="default")
        self.assertIs(engine.pick([allp, onep], "comment", "لینک", "M1"), onep)
        self.assertIsNone(engine.pick([allp, d], "comment", "سلام", ""))
        self.assertIs(engine.pick([allp, d], "dm", "سلام", ""), d)


class Humanize(TestCase):
    def setUp(self):
        self.b = Behavior.load()
        self.acc = Account.objects.create(kind="ig", external_id="A")
        self.c = Contact.objects.create(account=self.acc, external_id="u")

    def at(self, h, m=0):
        return timezone.make_aware(timezone.datetime(2026, 12, 10, h, m), humanize.TEH)

    def test_delay_range_and_order(self):
        now = self.at(12)
        rows = humanize.plan([{"text": "سلام"}, {"text": "قیمت ۱۲۰ هزار"}], self.c, self.b, now, None, rnd=Random(1))
        first = (rows[0].due_at - now).total_seconds()
        self.assertTrue(20 <= first <= 60, first)
        self.assertGreater(rows[1].due_at, rows[0].due_at)
        self.assertLess(rows[0].typing_at, rows[0].due_at)

    def test_off_hours_hold(self):
        rows = humanize.plan([{"text": "x"}], self.c, self.b, self.at(2), None, rnd=Random(1))
        lt = rows[0].due_at.astimezone(humanize.TEH)
        self.assertEqual(lt.hour, 9)

    def test_deadline_saves(self):
        now = self.at(2)
        dl = now + timedelta(hours=3)
        rows = humanize.plan([{"text": "x"}], self.c, self.b, now, dl, rnd=Random(1))
        self.assertLess(rows[0].due_at, dl)

    def test_instant(self):
        now = self.at(2)
        rows = humanize.plan([{"text": "x"}], self.c, self.b, now, None, instant=True, rnd=Random(1))
        self.assertLess((rows[0].due_at - now).total_seconds(), 6)


class Flow(TestCase):
    """event -> think -> pace, with WhatsApp sidecar mocked."""
    def setUp(self):
        b = Behavior.load()
        b.work_start, b.work_end, b.gap_min_s, b.gap_max_s = time(0, 0), time(23, 59, 59), 0, 0
        b.save()
        self.acc = Account.objects.create(kind="wa", external_id="me@s.whatsapp.net")
        Rule.objects.create(account=self.acc, name="price", trigger="dm", keywords=["قیمت"], messages=["سلام\n---\nقیمت ۱۰۰"])

    def test_debounce_merge_and_send(self):
        on_event({"src": "wa", "ev": {"id": "1", "jid": "98912@s.whatsapp.net", "text": "سلام"}})
        on_event({"src": "wa", "ev": {"id": "2", "jid": "98912@s.whatsapp.net", "text": "قیمت؟"}})
        thinks = Job.objects.filter(kind="think", status="queued")
        self.assertEqual(thinks.count(), 1)  # debounced
        think(thinks.first().payload)
        outs = Outbound.objects.order_by("seq")
        self.assertEqual([o.text for o in outs], ["سلام", "قیمت ۱۰۰"])
        Outbound.objects.update(due_at=timezone.now() - timedelta(seconds=1))
        with mock.patch("channels_.whatsapp.send") as send, mock.patch("channels_.whatsapp.typing"), mock.patch("channels_.whatsapp.read"):
            pace({})
            Account.objects.update(last_send_at=None)
            pace({})
        self.assertEqual([c.args[1] for c in send.call_args_list], ["سلام", "قیمت ۱۰۰"])

    def test_burst_rest_and_pause(self):
        b = Behavior.load()
        b.burst_size = 1
        b.save()
        c = Contact.objects.create(account=self.acc, external_id="x@s.whatsapp.net")
        now = timezone.now() - timedelta(seconds=1)
        Outbound.objects.create(contact=c, text="a", due_at=now)
        Outbound.objects.create(contact=c, text="b", due_at=now, seq=0)
        with mock.patch("channels_.whatsapp.send") as send, mock.patch("channels_.whatsapp.typing"), mock.patch("channels_.whatsapp.read"):
            pace({})
            Account.objects.update(last_send_at=None)
            pace({})
        self.assertEqual(send.call_count, 1)
        self.assertIsNotNone(Account.objects.get().rest_until)
        b.paused = True
        b.save()
        pace({})
        self.assertEqual(Outbound.objects.filter(status="held").count(), 1)

    def test_stop_word(self):
        on_event({"src": "wa", "ev": {"id": "9", "jid": "1@s.whatsapp.net", "text": "لغو"}})
        think(Job.objects.get(kind="think").payload)
        self.assertTrue(Contact.objects.get(external_id="1@s.whatsapp.net").opted_out)


class Hooks(TestCase):
    def test_zernio_signature_and_dedupe(self):
        import hashlib, hmac, json
        Setting.put("zernio_webhook_secret", "whs", secret=True)
        body = json.dumps({"id": "e1", "type": "message.received", "data": {}}).encode()
        sig = hmac.new(b"whs", body, hashlib.sha256).hexdigest()
        r = self.client.post("/hooks/zernio/", body, content_type="application/json", HTTP_X_ZERNIO_SIGNATURE=sig)
        self.assertEqual(r.status_code, 200)
        self.client.post("/hooks/zernio/", body, content_type="application/json", HTTP_X_ZERNIO_SIGNATURE=sig)
        self.assertEqual(Job.objects.filter(kind="event").count(), 1)
        bad = self.client.post("/hooks/zernio/", body, content_type="application/json", HTTP_X_ZERNIO_SIGNATURE="00")
        self.assertEqual(bad.status_code, 400)

    def test_wa_secret(self):
        r = self.client.post("/hooks/wa/", "{}", content_type="application/json", HTTP_X_WA_SECRET="wrong")
        self.assertEqual(r.status_code, 403)


class Pages(TestCase):
    def test_all_pages_render(self):
        from django.contrib.auth.models import User
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        acc = Account.objects.create(kind="ig", external_id="A", username="shop")
        r = Rule.objects.create(account=acc, name="n", messages=["x"])
        c = Contact.objects.create(account=acc, external_id="u", last_inbound=timezone.now())
        Inbound.objects.create(contact=c, text="سلام", external_id="i1")
        Outbound.objects.create(contact=c, text="hi", due_at=timezone.now())
        with mock.patch("channels_.whatsapp.status", return_value={"status": "qr"}), mock.patch("channels_.whatsapp.qr", return_value=None):
            for u in ["/", "/rules/", "/rules/new/", f"/rules/{r.pk}/", f"/rules/content/{acc.pk}/", "/rules/posts/", "/inbox/", f"/inbox/ig/dm/{c.pk}/", "/queue/", "/posts/", "/behavior/", "/accounts/wa/status/",
                      "/telegram/", "/telegram/?tab=reply", "/whatsapp/", "/whatsapp/?tab=reply", "/analytics/", "/settings/", "/settings/?tab=admins", "/settings/?tab=connect"]:
                self.assertEqual(self.client.get(u).status_code, 200, u)


class Sections(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")

    def test_calendar_switch(self):
        from core.templatetags.ui import dd
        import datetime as _d
        t = _d.datetime(2026, 12, 10, 12, tzinfo=_d.timezone.utc)
        self.assertEqual(dd(t), "۱۴۰۵/۰۹/۱۹")
        self.client.post("/settings/", {"act": "calendar", "calendar": "gregorian"})
        self.assertEqual(dd(t), "۲۰۲۶/۱۲/۱۰")

    def test_admin_add_rules(self):
        from django.contrib.auth.models import User
        self.client.post("/settings/?tab=admins", {"act": "admin_add", "username": "bob", "password": "weak"})
        self.assertFalse(User.objects.filter(username="bob").exists())
        self.client.post("/settings/?tab=admins", {"act": "admin_add", "username": "bob", "password": "Abcdef1!"})
        self.assertTrue(User.objects.filter(username="bob").exists())

    def test_ai_fallback_only_without_rule(self):
        tg = Account.objects.create(kind="tg", external_id="1", username="b")
        c = Contact.objects.create(account=tg, external_id="9", last_inbound=timezone.now())
        Setting.put("mode_tg", "ai")
        Inbound.objects.create(contact=c, text="قیمت؟", external_id="x1")
        with mock.patch("automation.ai.reply", return_value="۱۰۰ تومان") as m:
            think({"contact": c.id})
        m.assert_called_once()
        self.assertEqual(Outbound.objects.get(contact=c).text, "۱۰۰ تومان")
        Rule.objects.create(account=tg, name="r", keywords=["قیمت"], messages=["لیست"])
        Inbound.objects.create(contact=c, text="قیمت", external_id="x2")
        with mock.patch("automation.ai.reply") as m:
            think({"contact": c.id})
        m.assert_not_called()


class Bell(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")

    def test_notice_billing_and_read(self):
        from core.models import Notice
        import datetime as _d
        Notice.objects.create(kind="update", title="نسخهٔ جدید")
        Setting.put("billing_due", (timezone.localdate() + _d.timedelta(days=3)).isoformat())
        html = self.client.get("/").content.decode()
        self.assertIn("نسخهٔ جدید", html)
        self.assertIn("تا موعد پرداخت ماهانه", html)
        self.client.post("/notices/read/")
        self.assertNotIn("نسخهٔ جدید", self.client.get("/").content.decode())

    def test_far_due_date_silent(self):
        import datetime as _d
        Setting.put("billing_due", (timezone.localdate() + _d.timedelta(days=30)).isoformat())
        self.assertNotIn("موعد پرداخت", self.client.get("/").content.decode())

    def test_header_shows_connected_pages(self):
        Account.objects.create(kind="ig", external_id="A", username="shop.ir")
        self.assertIn("shop.ir", self.client.get("/").content.decode())
