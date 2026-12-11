import os
import tempfile
from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from automation.handlers import on_event
from channels_.models import Account
from publishing import service
from publishing.models import ScheduledPost

JPG = b"\xff\xd8\xff\xe0" + b"0" * 64
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 64


class Schedule(TestCase):
    def setUp(self):
        self._ov = override_settings(MEDIA_ROOT=tempfile.mkdtemp())
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")

    def when(self, h=5):
        if isinstance(h, float) or h == 0:
            return (timezone.localtime() + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M")
        return (timezone.localtime() + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M")

    def create(self, tab, name, data, ctype, h=5, **kw):
        d = dict(accounts=self.ig.id, type=kw.pop("type", "post"), caption="c", due_at=self.when(h), graduation="MANUAL")
        d.update(kw)
        d["media"] = [SimpleUploadedFile(name, data, content_type=ctype)]
        with mock.patch("channels_.zernio.create_post", return_value={"id": "zp1"}) as cp:
            r = self.client.post(f"/posts/new/?type={tab}", d)
        return r, cp

    def test_tabs_render_and_separate(self):
        for tab in ("post", "story", "trial"):
            self.assertEqual(self.client.get(f"/posts/?type={tab}").status_code, 200)
        self.create("post", "a.jpg", JPG, "image/jpeg")
        self.create("story", "s.jpg", JPG, "image/jpeg")
        self.create("trial", "t.mp4", MP4, "video/mp4")
        ids = lambda t: set(self.client.get(f"/posts/?type={t}").context["posts"].values_list("type", "trial"))
        self.assertEqual(ids("post"), {("post", False)})
        self.assertEqual(ids("story"), {("story", False)})
        self.assertEqual(ids("trial"), {("reel", True)})

    def test_story_and_trial_payload(self):
        r, cp = self.create("story", "s.jpg", JPG, "image/jpeg")
        self.assertEqual(cp.call_args[1]["platforms"][0]["platformSpecificData"], {"contentType": "story"})
        r, cp = self.create("trial", "t.mp4", MP4, "video/mp4")
        self.assertEqual(cp.call_args[1]["platforms"][0]["platformSpecificData"], {"trialParams": {"graduationStrategy": "MANUAL"}})

    def test_window_1h_to_72h(self):
        for h in (73, 0, 0.5, 0.9):
            self.create("post", "a.jpg", JPG, "image/jpeg", h=h)
            self.assertEqual(ScheduledPost.objects.count(), 0, h)
        for h in (1.1, 72):
            self.create("post", "a.jpg", JPG, "image/jpeg", h=h)
        self.assertEqual(ScheduledPost.objects.count(), 2)

    def test_trial_needs_video(self):
        self.create("trial", "t.jpg", JPG, "image/jpeg")
        self.assertEqual(ScheduledPost.objects.count(), 0)
        self.assertEqual(os.listdir(self.settings_media()), [])

    def settings_media(self):
        from django.conf import settings
        return settings.MEDIA_ROOT

    def test_files_removed_after_published_webhook(self):
        self.create("post", "a.jpg", JPG, "image/jpeg")
        sp = ScheduledPost.objects.get()
        self.assertEqual(len(os.listdir(self.settings_media())), 1)
        on_event({"src": "zernio", "ev": {"type": "post.published", "data": {"post": {"id": "zp1"}}}})
        sp.refresh_from_db()
        self.assertEqual((sp.status, sp.media), ("published", []))
        self.assertEqual(os.listdir(self.settings_media()), [])

    def test_failed_webhook_and_cancel_removes_file(self):
        self.create("post", "a.jpg", JPG, "image/jpeg")
        on_event({"src": "zernio", "ev": {"type": "post.failed", "data": {"post": {"id": "zp1", "error": "boom"}}}})
        sp = ScheduledPost.objects.get()
        self.assertEqual((sp.status, sp.error), ("failed", "boom"))
        self.create("story", "s.jpg", JPG, "image/jpeg")
        with mock.patch("channels_.zernio.delete_post") as dp:
            self.client.post(f"/posts/{ScheduledPost.objects.latest('id').pk}/delete/")
            dp.assert_called_once_with("zp1")
        self.assertEqual(os.listdir(self.settings_media()), [])

    def test_poll_fallback(self):
        self.create("post", "a.jpg", JPG, "image/jpeg")
        ScheduledPost.objects.update(due_at=timezone.now() - timedelta(hours=1))
        service.poll(lambda i: {"status": "published"}, timezone.now())
        self.assertEqual(ScheduledPost.objects.get().status, "published")
