import io
import os
import shutil
import subprocess
import tempfile
from unittest import mock
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from automation import flow as flowmod
from automation.handlers import pace, think
from automation.models import Contact, Inbound, Outbound, Rule
from channels_.models import Account
from core.models import Behavior
from jobs.worker import run_once


class Flow(TestCase):
    def test_parse_dump_roundtrip(self):
        s = "[قیمت]\nلیست قیمت\nخط دوم\n- سایت | https://a.com\n- بعدی\n\n[بعدی]\nتمام"
        f = flowmod.parse(s)
        self.assertEqual(f["قیمت"]["text"], "لیست قیمت\nخط دوم")
        self.assertEqual(f["قیمت"]["buttons"][0], {"title": "سایت", "url": "https://a.com"})
        self.assertEqual(f["قیمت"]["buttons"][1], {"title": "بعدی", "payload": "بعدی"})
        self.assertEqual(flowmod.parse(flowmod.dump(f)), f)

    def test_parse_errors(self):
        for bad in ("متن بدون عنوان", "[a]\n", "[a]\nx\n[a]\ny", "[a]\nx\n- b | ftp://x"):
            with self.assertRaises(ValueError, msg=bad):
                flowmod.parse(bad)

    def test_step_by_title_and_number(self):
        r = Rule(id=7, flow=flowmod.parse("[قیمت]\nx"))
        st = {"flow_rule": 7, "flow_btns": ["قیمت"]}
        self.assertEqual(flowmod.step(r, st, "قیمت")["text"], "x")
        self.assertEqual(flowmod.step(r, st, "۱")["text"], "x")
        self.assertIsNone(flowmod.step(r, st, "چیز دیگر"))
        self.assertIsNone(flowmod.step(r, {}, "قیمت"))


class Funnel(TestCase):
    def setUp(self):
        Behavior.load()
        self.acc = Account.objects.create(kind="tg", external_id="9", username="bot")
        self.rule = Rule.objects.create(account=self.acc, name="r", trigger="dm", keywords=["سلام"], messages=["خوش آمدی"],
                                        buttons=[{"title": "قیمت", "payload": "قیمت"}],
                                        flow=flowmod.parse("[قیمت]\nقیمت‌ها اینجاست\n- سایت | https://a.com"))
        self.c = Contact.objects.create(account=self.acc, external_id="1", last_inbound=timezone.now())

    def run_think(self, text, n):
        Inbound.objects.create(contact=self.c, text=text, external_id=f"i{n}")
        think({"contact": self.c.id})

    def test_button_press_runs_next_step(self):
        self.run_think("سلام", 1)
        self.assertEqual(Outbound.objects.get().text, "خوش آمدی")
        self.c.refresh_from_db()
        self.assertEqual(self.c.state["flow_rule"], self.rule.id)
        self.run_think("قیمت", 2)
        last = Outbound.objects.order_by("-id").first()
        self.assertEqual(last.text, "قیمت‌ها اینجاست")
        self.assertEqual(last.extra["buttons"], [{"title": "سایت", "url": "https://a.com"}])

    def test_random_variants_up_to_five(self):
        self.rule.messages = [f"v{i}" for i in range(5)]
        self.rule.save()
        seen = set()
        for i in range(60):
            Outbound.objects.all().delete()
            self.c.state = {}
            self.c.save()
            Rule.objects.update(hits=0)
            from automation.models import Run
            Run.objects.all().delete()
            self.run_think("سلام", 100 + i)
            seen.add(Outbound.objects.first().text)
        self.assertEqual(seen, {f"v{i}" for i in range(5)})

    def test_voice_item_queued_after_text(self):
        self.rule.voice = "voice/abc.src"
        self.rule.save()
        self.run_think("سلام", 1)
        rows = list(Outbound.objects.order_by("seq"))
        self.assertEqual([r.action for r in rows], ["dm", "voice"])
        self.assertEqual(rows[1].extra["voice"], "voice/abc")

    def test_voice_send_routes(self):
        self.rule.voice = "voice/abc.src"
        self.rule.save()
        self.run_think("سلام", 1)
        Outbound.objects.update(due_at=timezone.now(), typed=True)
        with mock.patch("automation.handlers.telegram.send") as s, mock.patch("automation.handlers.telegram.send_voice") as v:
            pace({})
            self.assertTrue(s.called)
            Outbound.objects.filter(action="dm").update(status="sent")
            Account.objects.update(last_send_at=None)
            pace({})
            v.assert_called_once()
            self.assertTrue(v.call_args[0][2].endswith("voice/abc.ogg"))


def tone90():
    p = tempfile.mktemp(suffix=".wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=90", p], check=True)
    return open(p, "rb").read()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class Form(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        self.tg = Account.objects.create(kind="tg", external_id="T", username="bot")

    def post(self, **kw):
        d = dict(ctype="direct", name="n", account=self.tg.id, trigger="dm", match="contains", messages_t="سلام", repeat="once", active="on")
        d.update(kw)
        return self.client.post("/rules/new/", d)

    def test_type_trigger_mismatch_rejected(self):
        r = self.post(ctype="post", account=self.ig.id, trigger="dm")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Rule.objects.count(), 0)

    def test_post_campaign_only_instagram(self):
        r = self.post(ctype="post", account=self.tg.id, trigger="comment")
        self.assertEqual(Rule.objects.count(), 0)
        r = self.post(ctype="post", account=self.ig.id, trigger="comment", media_id="123", public_t="a\n===\nb")
        self.assertEqual(r.status_code, 302)
        o = Rule.objects.get()
        self.assertEqual((o.media_id, o.public_replies), ("123", ["a", "b"]))

    def test_more_than_five_variants_rejected(self):
        self.post(messages_t="\n===\n".join("x%d" % i for i in range(6)))
        self.assertEqual(Rule.objects.count(), 0)

    def test_flow_step_needs_matching_button(self):
        self.post(flow_t="[قیمت]\nمتن")
        self.assertEqual(Rule.objects.count(), 0)
        self.post(flow_t="[قیمت]\nمتن", buttons_t="قیمت")
        self.assertEqual(Rule.objects.get().flow["قیمت"]["text"], "متن")

    def test_direct_clears_media_id(self):
        self.post(media_id="999")
        self.assertEqual(Rule.objects.get().media_id, "")

    def test_voice_limit_and_convert(self):
        def tone(sec):
            p = tempfile.mktemp(suffix=".wav")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}", p], check=True)
            return open(p, "rb").read()
        long_ = SimpleUploadedFile("a.wav", tone(125))
        self.post(voice=long_)
        self.assertEqual(Rule.objects.count(), 0)
        ok = SimpleUploadedFile("a.wav", tone(3))
        self.post(voice=ok)
        r = Rule.objects.get()
        self.assertTrue(r.voice_s in (3, 4))
        from django.conf import settings
        self.assertTrue(os.path.exists(os.path.join(settings.MEDIA_ROOT, r.voice_stem() + ".ogg")))
        self.assertTrue(os.path.exists(os.path.join(settings.MEDIA_ROOT, r.voice_stem() + ".m4a")))

    def test_ninety_seconds_is_allowed_now(self):
        self.post(voice=SimpleUploadedFile("m.wav", tone90()))
        self.assertIn(Rule.objects.get().voice_s, (90, 91))

    def test_large_file_ok_only_duration_matters(self):
        """A 3 s lossless WAV of >10 MB passes: size is no longer a limit, duration is."""
        p = tempfile.mktemp(suffix=".wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
                        "-ar", "192000", "-ac", "2", "-c:a", "pcm_s32le", p], check=True)
        data = open(p, "rb").read()
        self.assertGreater(len(data), 10 * 1024 * 1024)
        self.post(voice=SimpleUploadedFile("big.wav", data))
        r = Rule.objects.get()
        self.assertIn(r.voice_s, (8, 9))

    def test_content_list_defensive(self):
        rows = [{"id": "p1", "published": True, "kind": "post", "title": "t", "url": ""}, {"id": "s1", "published": False, "kind": "story", "title": "", "url": ""}]
        with mock.patch("channels_.zernio.content", return_value=rows):
            j = self.client.get(f"/rules/content/{self.ig.id}/?kind=post").json()
        self.assertEqual([x["id"] for x in j["rows"]], ["p1"])
        self.assertEqual(self.client.get(f"/rules/content/{self.tg.id}/").status_code, 404)

    def test_test_send_needs_contact(self):
        r = Rule.objects.create(account=self.tg, name="x", messages=["m"])
        self.client.post(f"/rules/{r.pk}/test/")
        self.assertEqual(Outbound.objects.count(), 0)
        Contact.objects.create(account=self.tg, external_id="5")
        self.client.post(f"/rules/{r.pk}/test/")
        self.assertTrue(Outbound.objects.get().text.startswith("[تست]"))
