from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation.models import Contact, Inbound, Rule, Run
from channels_.models import Account
from crm.models import Profile
from crm import views as cv


class Crm(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="IG", username="shop")
        self.wa = Account.objects.create(kind="wa", external_id="WA", username="wa")
        self.n = 0
        self.a = self.mk(self.ig, "a", "سارا"); self.b = self.mk(self.ig, "b", "علی"); self.w = self.mk(self.wa, "w", "رضا")

    def mk(self, acc, ext, name, days_ago=1):
        c = Contact.objects.create(account=acc, external_id=ext, name=name, username=ext, last_inbound=timezone.now())
        self.n += 1
        i = Inbound.objects.create(contact=c, kind="dm", text="سلام " + name, external_id=f"e{self.n}")
        Inbound.objects.filter(pk=i.pk).update(created=timezone.now() - timedelta(days=days_ago))
        return c

    def names(self, qs=""):
        r = self.client.get("/customers/" + qs); self.assertEqual(r.status_code, 200)
        return {x["c"].name for x in r.context["rows"]}

    def test_every_contact_is_listed_without_any_setup_and_defaults_to_new(self):
        self.assertEqual(self.names(), {"سارا", "علی", "رضا"})
        self.assertEqual(self.names("?stage=new"), {"سارا", "علی", "رضا"})

    def test_filters_stage_platform_tag_search_and_followup(self):
        Profile.objects.create(contact=self.a, stage="customer", tags=["VIP"], city="تهران", follow_at=timezone.localdate())
        self.assertEqual(self.names("?stage=customer"), {"سارا"})
        self.assertEqual(self.names("?stage=new"), {"علی", "رضا"})
        self.assertEqual(self.names("?p=wa"), {"رضا"})
        self.assertEqual(self.names("?tag=VIP"), {"سارا"})
        self.assertEqual(self.names("?q=تهران"), {"سارا"})
        self.assertEqual(self.names("?follow=1"), {"سارا"})
        self.assertEqual(self.names("?stage=bogus&p=zz"), {"سارا", "علی", "رضا"})        # unknown filter values are ignored, not errors

    def test_save_creates_profile_and_cleans_input(self):
        r = self.client.post(f"/customers/{self.b.pk}/", {"stage": "interested", "tags": " VIP ، پرسید قیمت,VIP, ,x" + "y" * 40, "phone": "۰۹۱۲ ۳۴۵-۶۷۸۹", "email": "a@b.com", "city": " شیراز ", "note": "تماس بگیریم", "follow_at": "۲۰۲۶-12-20"})
        self.assertEqual(r.status_code, 302)
        p = Profile.objects.get(contact=self.b); self.b.refresh_from_db()
        self.assertEqual((p.stage, p.city, str(p.follow_at)), ("interested", "شیراز", "2026-12-20"))
        self.assertEqual(p.tags[:2], ["VIP", "پرسید قیمت"]); self.assertEqual(len(p.tags), 3); self.assertTrue(all(len(t) <= 24 for t in p.tags))
        self.assertEqual(self.b.phone, "09123456789")

    def test_bad_input_is_refused_and_nothing_saved(self):
        for bad in ({"stage": "hacker"}, {"stage": "new", "phone": "abc"}, {"stage": "new", "email": "no-at"}, {"stage": "new", "follow_at": "31/31/31"}):
            r = self.client.post(f"/customers/{self.a.pk}/", bad)
            self.assertEqual(r.status_code, 200, bad)
        self.assertFalse(Profile.objects.exists())

    def test_saving_never_touches_chat_data(self):
        before = (Inbound.objects.count(), self.a.human, self.a.opted_out, self.a.conversation_id)
        self.client.post(f"/customers/{self.a.pk}/", {"stage": "lost", "note": "x"})
        self.a.refresh_from_db()
        self.assertEqual((Inbound.objects.count(), self.a.human, self.a.opted_out, self.a.conversation_id), before)

    def test_profile_page_shows_history_and_source(self):
        rule = Rule.objects.create(account=self.ig, name="کمپین قیمت", trigger="dm", messages=["x"])
        Run.objects.create(rule=rule, contact=self.a, event_id="1")
        h = self.client.get(f"/customers/{self.a.pk}/").content.decode()
        self.assertIn("کمپین قیمت", h); self.assertIn("سلام سارا", h); self.assertIn(f"/inbox/ig/dm/{self.a.pk}/", h)
        self.assertIn(f"/whatsapp/chat/{self.w.pk}/", self.client.get(f"/customers/{self.w.pk}/").content.decode())

    def test_stats_numbers_are_exact(self):
        old = self.mk(self.ig, "old", "قدیمی", days_ago=60)
        Profile.objects.create(contact=self.a, stage="customer", tags=["VIP"], email="a@b.com"); self.w.phone = "0912"; self.w.save()
        r = self.client.get("/customers/stats/?days=30"); self.assertEqual(r.status_code, 200); x = r.context
        self.assertEqual((x["total"], x["new_n"], x["active"], x["customers"], x["got_phone"], x["got_mail"]), (4, 3, 3, 1, 1, 1))
        self.assertEqual(x["conv"], 25.0); self.assertEqual(sum(w["n"] for w in x["weeks"]), 3)      # the 60-day-old contact is outside the 8-week chart
        self.assertEqual({p["label"]: p["n"] for p in x["plat_rows"]}, {"اینستاگرام": 3, "واتس‌اپ": 1})
        self.assertEqual(self.client.get("/customers/stats/?days=zzz").status_code, 200)

    def test_empty_database_pages_render(self):
        Contact.objects.all().delete()
        for u in ("/customers/", "/customers/stats/"):
            self.assertEqual(self.client.get(u).status_code, 200, u)

    def test_login_required_and_unknown_contact(self):
        self.assertEqual(self.client.get("/customers/99999/").status_code, 404)
        self.client.logout()
        for u in ("/customers/", "/customers/stats/", f"/customers/{self.a.pk}/"):
            self.assertEqual(self.client.get(u).status_code, 302, u)
        self.assertEqual(self.client.post(f"/customers/{self.a.pk}/", {"stage": "lost"}).status_code, 302)
        self.assertFalse(Profile.objects.exists())
