from datetime import timedelta
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from automation.models import Contact, Inbound, Outbound, Rule, Run
from channels_.models import Account
from inbox import views as iv
from inbox.models import ReadMark, WaMsg


class InboxTabs(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="IG", username="shop")
        self.wa = Account.objects.create(kind="wa", external_id="WA", username="wa")
        self.tg = Account.objects.create(kind="tg", external_id="TG", username="tg")
        self.now = timezone.now()
        mk = lambda acc, ext, **k: Contact.objects.create(account=acc, external_id=ext, name=ext, last_inbound=self.now, conversation_id="cv" + ext, **k)
        self.a, self.b, self.cmt = mk(self.ig, "a"), mk(self.ig, "b"), mk(self.ig, "c")
        self.w, self.t = mk(self.wa, "w"), mk(self.tg, "t")
        n = [0]
        def inb(c, kind, text, cid=""):
            n[0] += 1
            return Inbound.objects.create(contact=c, kind=kind, text=text, comment_id=cid, external_id=f"e{n[0]}")
        inb(self.a, "dm", "سلام دایرکت"); inb(self.b, "story_reply", "ریپلای استوری"); inb(self.cmt, "comment", "قیمت؟", "cm1")
        inb(self.w, "dm", "سلام واتس"); inb(self.t, "dm", "سلام تلگرام")
        WaMsg.objects.create(contact=self.w, wa_id="w1", text="سلام واتس", at=self.now)       # WhatsApp lists come from the mirror
        self.inb = inb

    def names(self, url):
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return {x.name for x in r.context["rows"]}

    def test_every_tab_lists_only_its_own_conversations(self):
        self.assertEqual(self.names("/inbox/ig/dm/"), {"a"})
        self.assertEqual(self.names("/inbox/ig/story/"), {"b"})
        self.assertEqual(self.names("/inbox/ig/comment/"), {"c"})
        self.assertEqual(self.names("/whatsapp/chat/"), {"w"})
        self.assertEqual(self.names("/telegram/chat/"), {"t"})

    def test_bad_tabs_and_foreign_contacts_are_404(self):
        for u in ("/inbox/wa/dm/", "/inbox/tg/dm/", "/inbox/wa/story/", "/inbox/xx/dm/", "/inbox/ig/nope/", f"/inbox/wa/dm/{self.a.pk}/", f"/inbox/ig/dm/{self.w.pk}/", "/inbox/tg/comment/"):
            self.assertEqual(self.client.get(u).status_code, 404, u)

    def test_unread_clears_on_open_and_returns_with_new_message(self):
        cnt = lambda: iv.unread_counts()[("ig", "dm")]
        self.assertEqual(cnt(), 1)
        self.client.get(f"/inbox/ig/dm/{self.a.pk}/")
        self.assertEqual(cnt(), 0)
        self.inb(self.a, "dm", "هنوز اینجا هستم")
        self.assertEqual(cnt(), 1)
        self.assertEqual(iv.unread_counts()[("ig", "story")], 1)       # other tabs unaffected by opening a direct chat
        self.assertTrue(ReadMark.objects.filter(contact=self.a, tab="dm").exists())
        self.assertFalse(ReadMark.objects.filter(contact=self.a, tab="story").exists())

    def test_sidebar_badge_total_and_unread_filter(self):
        cache.clear()
        self.assertEqual(iv.unread_total(), 5)
        self.assertContains(self.client.get("/inbox/"), 'class="nbadge"')
        self.client.get(f"/inbox/ig/dm/{self.a.pk}/")
        self.assertEqual(self.names("/inbox/ig/dm/?unread=1"), set())
        self.assertEqual(self.names("/inbox/ig/dm/?q=دایرکت"), {"a"})
        self.assertEqual(self.names("/inbox/ig/dm/?q=واتس"), set())

    def test_direct_reply_goes_to_queue_as_manual_dm_and_stops_bot(self):
        Outbound.objects.create(contact=self.a, text="auto", due_at=self.now + timedelta(minutes=5))
        r = self.client.post(f"/inbox/ig/dm/{self.a.pk}/", {"act": "reply", "text": "  پاسخ من  "})
        self.assertEqual(r.status_code, 302)
        o = Outbound.objects.get(manual=True)
        self.assertEqual((o.action, o.text, o.extra.get("tab")), ("dm", "پاسخ من", "dm"))
        self.assertEqual(Outbound.objects.get(text="auto").status, "cancelled")
        self.assertEqual(self.client.post(f"/inbox/ig/dm/{self.a.pk}/", {"act": "reply", "text": "x" * 1001}).status_code, 302)
        self.assertEqual(Outbound.objects.filter(manual=True).count(), 1)         # too long: nothing queued
        self.client.post(f"/inbox/ig/dm/{self.a.pk}/", {"act": "reply", "text": "   "})
        self.assertEqual(Outbound.objects.filter(manual=True).count(), 1)

    def test_comment_reply_modes_public_and_private(self):
        u = f"/inbox/ig/comment/{self.cmt.pk}/"
        self.client.post(u, {"act": "reply", "text": "ممنون", "mode": "public", "comment_id": "cm1"})
        self.client.post(u, {"act": "reply", "text": "دایرکت بدم", "mode": "private", "comment_id": "cm1"})
        self.assertEqual(list(Outbound.objects.filter(manual=True).order_by("id").values_list("action", "comment_id")), [("public_reply", "cm1"), ("private_reply", "cm1")])
        self.client.post(u, {"act": "reply", "text": "جعلی", "mode": "public", "comment_id": "someone-elses"})
        self.assertEqual(Outbound.objects.filter(manual=True).count(), 2)          # a comment that is not this contact's is refused

    def test_thread_shows_only_the_tab_s_traffic(self):
        self.inb(self.a, "story_reply", "استوری همین نفر")
        rule = Rule.objects.create(account=self.ig, name="r", trigger="story_reply", messages=["x"])
        run = Run.objects.create(rule=rule, contact=self.a, event_id="ev")
        Outbound.objects.create(contact=self.a, run=run, text="پاسخ استوری ربات", due_at=self.now, status="sent", sent_at=self.now)
        Outbound.objects.create(contact=self.a, text="پاسخ دایرکت دستی", manual=True, extra={"tab": "dm"}, due_at=self.now, status="sent", sent_at=self.now)
        dm = self.client.get(f"/inbox/ig/dm/{self.a.pk}/messages/").content.decode()
        st = self.client.get(f"/inbox/ig/story/{self.a.pk}/messages/").content.decode()
        self.assertIn("سلام دایرکت", dm); self.assertIn("پاسخ دایرکت دستی", dm)
        self.assertNotIn("استوری همین نفر", dm); self.assertNotIn("پاسخ استوری ربات", dm)
        self.assertIn("استوری همین نفر", st); self.assertIn("پاسخ استوری ربات", st)
        self.assertNotIn("پاسخ دایرکت دستی", st)

    def test_window_banner_only_when_closed(self):
        self.a.last_inbound = self.now - timedelta(hours=30); self.a.save()
        self.assertContains(self.client.get(f"/inbox/ig/dm/{self.a.pk}/"), "پنجرهٔ ۲۴ ساعته")
        self.a.last_inbound = self.now; self.a.save()
        self.assertNotContains(self.client.get(f"/inbox/ig/dm/{self.a.pk}/"), "پنجرهٔ ۲۴ ساعته")

    def test_toggle_human_and_login_required(self):
        self.client.post(f"/telegram/chat/{self.t.pk}/", {"act": "toggle_human"})
        self.t.refresh_from_db(); self.assertTrue(self.t.human)
        self.client.logout()
        self.assertEqual(self.client.get("/inbox/").status_code, 302)
        self.assertEqual(self.client.post(f"/inbox/ig/dm/{self.a.pk}/", {"act": "reply", "text": "x"}).status_code, 302)
        self.assertEqual(Outbound.objects.filter(manual=True).count(), 0)
