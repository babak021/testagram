from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation import gate
from automation.handlers import pace, think
from automation.models import Contact, Inbound, Outbound, Rule
from channels_.models import Account
from core.models import Behavior


class Decide(TestCase):
    def test_matrix(self):
        self.assertEqual(gate.decide(True, False), "deliver")
        self.assertEqual(gate.decide(True, True), "deliver")
        self.assertEqual(gate.decide(False, False), "ask")
        self.assertEqual(gate.decide(False, True), "again")
        self.assertEqual(gate.decide(None, False), "ask")
        self.assertEqual(gate.decide(None, True), "deliver")  # fails open after a tap

    def test_tap_by_payload_or_title(self):
        self.assertTrue(gate.is_tap(gate.VERIFIED, {}))
        self.assertTrue(gate.is_tap("فالو کردم", {}))
        self.assertTrue(gate.is_tap("دنبال کردم", {"i_followed": "دنبال کردم"}))
        self.assertFalse(gate.is_tap("سلام", {}))

    def test_five_default_texts_each(self):
        self.assertEqual((len(gate.DEFAULT_ASK), len(gate.DEFAULT_AGAIN)), (5, 5))
        from automation.suggest import S
        self.assertTrue(all(len(v) == 5 for v in S.values()))
        self.assertTrue(all(len(x) < 110 for v in S.values() for x in v))


class Flow(TestCase):
    def setUp(self):
        Behavior.load()
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        self.rule = Rule.objects.create(account=self.ig, name="g", trigger="dm", keywords=["قیمت"], messages=["لینک شما"], require_follow=True,
                                        follow_gate={"ask": ["فالو کن"], "again": ["هنوز نه"], "i_followed": "فالو کردم"})
        self.c = Contact.objects.create(account=self.ig, external_id="u1", conversation_id="cv", last_inbound=timezone.now())
        self.n = 0

    def say(self, text, follows):
        self.n += 1
        Inbound.objects.create(contact=self.c, text=text, external_id=f"i{self.n}")
        with mock.patch("channels_.zernio.is_follower", return_value=follows):
            think({"contact": self.c.id})
        return list(Outbound.objects.order_by("id"))

    def texts(self):
        return [o.text for o in Outbound.objects.order_by("id")]

    def test_follower_gets_message_directly(self):
        self.say("قیمت", True)
        self.assertEqual(self.texts(), ["لینک شما"])

    def test_non_follower_asked_then_again_then_delivered(self):
        self.say("قیمت", False)
        self.assertEqual(self.texts(), ["فالو کن"])
        o = Outbound.objects.get()
        self.assertEqual([b["title"] for b in o.extra["buttons"]], ["باز کردن پروفایل", "فالو کردم"])
        self.assertTrue(o.extra["buttons"][0]["url"].endswith("/shop"))
        self.say("فالو کردم", False)           # tapped but still not following
        self.assertEqual(self.texts()[-1], "هنوز نه")
        self.assertNotIn("لینک شما", self.texts())
        self.say(gate.VERIFIED, True)           # followed now
        self.assertEqual(self.texts()[-1], "لینک شما")

    def test_unknown_asks_then_fails_open_on_tap(self):
        self.say("قیمت", None)
        self.assertEqual(self.texts(), ["فالو کن"])
        self.say("فالو کردم", None)
        self.assertEqual(self.texts()[-1], "لینک شما")

    def test_lookup_error_is_unknown_not_crash(self):
        self.n += 1
        Inbound.objects.create(contact=self.c, text="قیمت", external_id="x")
        with mock.patch("channels_.zernio.is_follower", side_effect=RuntimeError("down")):
            think({"contact": self.c.id})
        self.assertEqual(self.texts(), ["فالو کن"])

    def test_telegram_and_whatsapp_ignore_the_gate(self):
        tg = Account.objects.create(kind="tg", external_id="T", username="bot")
        r = Rule.objects.create(account=tg, name="t", trigger="dm", messages=["سلام"], require_follow=True)
        c = Contact.objects.create(account=tg, external_id="5")
        Inbound.objects.create(contact=c, text="hi", external_id="t1")
        think({"contact": c.id})
        self.assertEqual(Outbound.objects.get(contact=c).text, "سلام")


class FormGate(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")

    def post(self, **kw):
        d = dict(ctype="direct", name="n", account=self.ig.id, trigger="dm", match="contains", messages_t="سلام", repeat="once", active="on", require_follow="on",
                 gate_ask_t="a\n===\nb", gate_again_t="c")
        d.update(kw)
        return self.client.post("/rules/new/", d)

    def test_gate_saves_without_any_test(self):
        self.post()
        r = Rule.objects.get()
        self.assertEqual(r.follow_gate["ask"], ["a", "b"])
        self.assertTrue(r.require_follow)

    def test_gate_rejected_for_telegram(self):
        tg = Account.objects.create(kind="tg", external_id="T", username="bot")
        self.post(account=tg.id, gate_ok="1")
        self.assertEqual(Rule.objects.count(), 0)

    def test_more_than_five_gate_texts_rejected(self):
        self.post(gate_ok="1", gate_ask_t="\n===\n".join(str(i) for i in range(6)))
        self.assertEqual(Rule.objects.count(), 0)

    def test_follow_test_endpoint(self):
        Contact.objects.create(account=self.ig, external_id="77", username="sara")
        with mock.patch("channels_.zernio.call", return_value={"isFollower": True}):
            j = self.client.post(f"/rules/follow-test/{self.ig.pk}/", {"who": "@sara"}).json()
        self.assertEqual((j["ok"], j["follows"]), (True, True))
        j = self.client.post(f"/rules/follow-test/{self.ig.pk}/", {"who": "ghost"}).json()
        self.assertFalse(j["ok"])
        with mock.patch("channels_.zernio.call", return_value={"isFollower": None, "unavailableReason": "no_consent"}):
            j = self.client.post(f"/rules/follow-test/{self.ig.pk}/", {"who": "sara"}).json()
        self.assertEqual((j["ok"], j["follows"]), (False, None))
