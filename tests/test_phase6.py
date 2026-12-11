from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation.handlers import think
from automation.models import Contact, Inbound, Outbound, Rule
from automation.suggest import S
from channels_.models import Account
from core.models import Behavior


class Reminder(TestCase):
    def setUp(self):
        Behavior.load()
        self.tg = Account.objects.create(kind="ig", external_id="T", username="bot")   # reminders are an Instagram campaign feature; WA/TG templates hand off to a human
        self.rule = Rule.objects.create(account=self.tg, name="r", trigger="dm", keywords=["قیمت"], messages=["لیست"],
                                        reminders=["یادآوری یک"], repeat="always")  # even a stale "always" must not loop
        self.c = Contact.objects.create(account=self.tg, external_id="1", conversation_id="cv", last_inbound=__import__("django.utils.timezone", fromlist=["x"]).now())
        self.n = 0

    def say(self, t):
        self.n += 1
        Inbound.objects.create(contact=self.c, text=t, external_id=f"i{self.n}")
        think({"contact": self.c.id})
        return [o.text for o in Outbound.objects.order_by("id")]

    def test_once_then_single_reminder_then_silence(self):
        self.assertEqual(self.say("قیمت"), ["لیست"])
        self.assertEqual(self.say("قیمت"), ["لیست", "یادآوری یک"])
        self.assertEqual(self.say("قیمت"), ["لیست", "یادآوری یک"])   # third time: nothing more
        self.assertEqual(self.say("قیمت"), ["لیست", "یادآوری یک"])

    def test_default_reminders_when_none_saved(self):
        self.rule.reminders = []
        self.rule.save()
        self.say("قیمت")
        out = self.say("قیمت")
        self.assertIn(out[-1].replace("{{name}}", "").strip(), [x.replace("{{name}}", "").strip() for x in S["reminder"]] + [x.replace("{{name}} جان، ", "جان، ") for x in S["reminder"]] or out[-1])
        self.assertEqual(len(out), 2)


class Form(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.tg = Account.objects.create(kind="ig", external_id="T", username="bot")   # the campaign builder is Instagram-only

    def post(self, **kw):
        d = dict(ctype="direct", name="n", account=self.tg.id, trigger="dm", messages_t="سلام", active="on")
        d.update(kw)
        return self.client.post("/rules/new/", d)

    def test_saved_forced_once_and_contains_even_if_posted(self):
        self.post(repeat="always", match="exact", reminder_t="a\n===\nb")
        r = Rule.objects.get()
        self.assertEqual((r.repeat, r.match, r.exclude, r.reminders), ("once", "contains", [], ["a", "b"]))

    def test_dm_char_caps(self):
        self.post(messages_t="x" * 1001)
        self.assertEqual(Rule.objects.count(), 0)
        self.post(messages_t="x" * 641, buttons_t="دکمه")
        self.assertEqual(Rule.objects.count(), 0)
        self.post(messages_t="x" * 640, buttons_t="دکمه")
        self.assertEqual(Rule.objects.count(), 1)

    def test_public_reply_cap_and_five_limit(self):
        ig = Account.objects.create(kind="ig", external_id="A", username="s")
        base = dict(ctype="post", account=ig.id, trigger="comment")
        self.post(public_t="y" * 301, **base)
        self.post(reminder_t="\n===\n".join("r%d" % i for i in range(6)))
        self.assertEqual(Rule.objects.count(), 0)

    def test_page_has_no_removed_controls(self):
        h = self.client.get("/rules/new/").content.decode()
        for gone in ("کلمات مستثنا", "id=\"id_match\"", "id=\"id_repeat\"", "id=\"id_instant\"", "نسخهٔ تصادفی", "مثل <bdi dir=\"ltr\">ManyChat"):
            self.assertNotIn(gone, h, gone)
        self.assertIn("iph-screen", h)
        self.assertIn('id="liveBtn"', h)

    def test_all_suggestions_are_five_and_short(self):
        self.assertTrue(all(len(v) == 5 for v in S.values()))
        self.assertIn("reminder", S)
