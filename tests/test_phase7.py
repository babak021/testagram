from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation.handlers import think
from automation.models import Contact, Inbound, Outbound, Rule
from channels_.models import Account
from core.models import Behavior


class Switch(TestCase):
    def setUp(self):
        Behavior.load()
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        self.r = Rule.objects.create(account=self.ig, name="k", trigger="comment", media_id="p1", messages=["سلام"])
        self.c = Contact.objects.create(account=self.ig, external_id="u", conversation_id="cv", last_inbound=timezone.now())
        self.n = 0

    def comment(self, media="p1"):
        self.n += 1
        Inbound.objects.create(contact=self.c, kind="comment", text="قیمت", media_id=media, comment_id=f"c{self.n}", external_id=f"e{self.n}")
        think({"contact": self.c.id})

    def sw(self, **d):
        return self.client.post(f"/rules/{self.r.pk}/switch/", d)

    def test_off_forever_then_on(self):
        self.assertFalse(self.sw(mode="off").json()["active"])
        self.comment()
        self.assertEqual(Outbound.objects.count(), 0)
        self.assertTrue(self.sw(mode="on").json()["active"])
        self.comment()
        self.assertEqual(Outbound.objects.count(), 1)

    def test_timer_turns_campaign_on_by_itself(self):
        r = self.sw(mode="hours", hours="2").json()
        self.assertTrue(r["until"] and not r["active"])
        self.comment()
        self.assertEqual(Outbound.objects.count(), 0)
        Rule.objects.update(resume_at=timezone.now() - timedelta(minutes=1))   # time passed
        self.comment()
        self.assertEqual(Outbound.objects.count(), 1)
        self.r.refresh_from_db()
        self.assertTrue(self.r.active and self.r.resume_at is None)

    def test_timer_validation(self):
        for bad in ("", "abc", "0", "99999"):
            self.assertEqual(self.sw(mode="hours", hours=bad).status_code, 400, bad)
        self.assertEqual(self.sw(mode="zzz").status_code, 400)

    def test_list_has_switch_and_posts_page_has_none(self):
        self.assertIn('class="rsw"', self.client.get("/rules/?type=post").content.decode())
        h = self.client.get("/rules/posts/").content.decode()
        self.assertNotIn("switchUI", h)
        self.assertNotIn("خاموش با تایمر", h)

    def test_one_campaign_per_post(self):
        base = dict(ctype="post", name="n2", account=self.ig.id, trigger="comment", messages_t="x", media_id="p1")
        self.client.post("/rules/new/", base)
        self.assertEqual(Rule.objects.count(), 1)           # p1 already has one
        self.client.post("/rules/new/", {**base, "media_id": "p2"})
        self.assertEqual(Rule.objects.count(), 2)


class HumanBehaviour(TestCase):
    def test_pausebar_gone_from_campaign_pages(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        Account.objects.create(kind="ig", external_id="A", username="s")
        for u in ("/rules/", "/rules/posts/"):
            h = self.client.get(u).content.decode()
            self.assertNotIn("پاسخ‌دهی فعال است", h, u)
            self.assertIn("/behavior/", h)

    def test_queue_page_edits_and_saves_behaviour(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        h = self.client.get("/queue/").content.decode()
        self.assertIn("رفتار انسانی در ارسال", h)
        b = Behavior.load()
        d = {f: getattr(b, f) for f in ("debounce_s", "delay_min_s", "delay_max_s", "cps_min", "cps_max", "gap_min_s", "gap_max_s", "comment_delay_min_s",
                                        "comment_delay_max_s", "burst_size", "rest_min_m", "rest_max_m", "daily_cap")}
        d.update(work_start="08:00", work_end="22:00", delay_min_s=30, delay_max_s=90, next="queue")
        r = self.client.post("/behavior/", d)
        self.assertRedirects(r, "/queue/")
        b.refresh_from_db()
        self.assertEqual((b.delay_min_s, b.delay_max_s), (30, 90))
        d["delay_min_s"] = 100
        self.assertContains(self.client.post("/behavior/", d), "رفتار انسانی در ارسال")  # error re-rendered on the queue page

    def test_gate_reask_is_not_instant(self):
        from unittest import mock
        Behavior.load()
        ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        Rule.objects.create(account=ig, name="g", trigger="dm", messages=["لینک"], require_follow=True, follow_gate={"i_followed": "فالو کردم"})
        c = Contact.objects.create(account=ig, external_id="u", conversation_id="cv", last_inbound=timezone.now())
        Inbound.objects.create(contact=c, text="x", external_id="1")
        with mock.patch("channels_.zernio.is_follower", return_value=False):
            think({"contact": c.id})
        Inbound.objects.create(contact=c, text="فالو کردم", external_id="2")
        with mock.patch("channels_.zernio.is_follower", return_value=False):
            think({"contact": c.id})
        last = Outbound.objects.order_by("-id").first()
        self.assertGreaterEqual((last.due_at - timezone.now()).total_seconds(), 10)
