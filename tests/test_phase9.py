from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from channels_.models import Account
from publishing.models import ScheduledPost
import os
import subprocess
import tempfile

from tests.test_phase3 import JPG, MP4


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class Schedule(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")

    def post(self, kind, files, h=5, caption="c"):
        due = (timezone.localtime() + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M")
        d = dict(kind=kind, accounts=self.ig.id, caption=caption, due_at=due, graduation="MANUAL", media=files)
        with mock.patch("channels_.zernio.create_post", return_value={"id": "z"}) as cp:
            r = self.client.post("/posts/new/", d)
        return r, cp

    def test_nav_is_post_story_trial_schedule(self):
        for u in ("/posts/", "/posts/?type=story", "/posts/?type=trial", "/posts/new/"):
            h = self.client.get(u).content.decode()
            nav = h[h.index("camp-sec"):]
            nav = nav[:nav.index("</nav>")]
            self.assertEqual(nav.count("<a "), 4, u)
            for w in ("پست", "استوری", "ترایل", "زمان‌بندی"):
                self.assertIn(f"{w} " if w != "زمان‌بندی" else f"<span>{w}</span>", nav, (u, w))
            self.assertNotIn("در انتظار", nav)

    def test_each_kind_saves_with_the_right_type(self):
        img = lambda: SimpleUploadedFile("a.jpg", JPG, content_type="image/jpeg")
        vid = lambda: SimpleUploadedFile("a.mp4", MP4, content_type="video/mp4")
        cases = [("post", [img()], "post", False), ("carousel", [img(), img()], "carousel", False), ("reel", [vid()], "reel", False),
                 ("story", [img()], "story", False), ("trial", [vid()], "reel", True)]
        for kind, files, typ, trial in cases:
            r, _ = self.post(kind, files)
            self.assertEqual(r.status_code, 302, kind)
        got = sorted(ScheduledPost.objects.values_list("type", "trial"))
        self.assertEqual(got, sorted((t, tr) for _, _, t, tr in cases))

    def test_carousel_needs_2_to_20_files(self):
        img = lambda: SimpleUploadedFile("a.jpg", JPG, content_type="image/jpeg")
        self.post("carousel", [img()])
        self.post("carousel", [img() for _ in range(21)])
        self.assertEqual(ScheduledPost.objects.count(), 0)
        self.post("carousel", [img() for _ in range(20)])
        self.assertEqual(ScheduledPost.objects.count(), 1)

    def test_caption_instagram_limits(self):
        img = lambda: [SimpleUploadedFile("a.jpg", JPG, content_type="image/jpeg")]
        self.post("post", img(), caption="x" * 2201)
        self.post("post", img(), caption=" ".join(f"#t{i}" for i in range(31)))
        self.assertEqual(ScheduledPost.objects.count(), 0)
        self.post("post", img(), caption=" ".join(f"#t{i}" for i in range(30)) + " " + "x" * 100)
        self.assertEqual(ScheduledPost.objects.count(), 1)

    def test_page_has_day_hour_minute_pickers_and_limits(self):
        h = self.client.get("/posts/new/").content.decode()
        for k in ('id="dDay"', 'id="dHour"', 'id="dMin"', 'name="kind"', "حداقل ۱ ساعت", "۷۲", "ثبت زمان‌بندی"):
            self.assertIn(k, h, k)
        self.assertEqual(h.count('name="kind"'), 5)
        self.assertNotIn('type="datetime-local"', h)

    def test_exact_minute_is_kept(self):
        due = (timezone.localtime() + timedelta(hours=3)).replace(minute=37, second=0, microsecond=0)
        d = dict(kind="post", accounts=self.ig.id, caption="c", due_at=due.strftime("%Y-%m-%dT%H:%M"), media=[SimpleUploadedFile("a.jpg", JPG, content_type="image/jpeg")])
        with mock.patch("channels_.zernio.create_post", return_value={"id": "z"}):
            self.client.post("/posts/new/", d)
        self.assertEqual(timezone.localtime(ScheduledPost.objects.get().due_at).minute, 37)


def clip(sec):
    p = tempfile.mktemp(suffix=".mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={sec}", "-pix_fmt", "yuv420p", p], check=True)
    return open(p, "rb").read()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class Limits(TestCase):
    setUp = Schedule.setUp
    post = Schedule.post
    def one(self, kind, name, data, ctype):
        r, _ = self.post(kind, [SimpleUploadedFile(name, data, content_type=ctype)])
        return ScheduledPost.objects.count()

    def test_image_over_8mb_rejected_8mb_ok(self):
        big = JPG + b"0" * (8 * 1024 * 1024)
        self.assertEqual(self.one("post", "a.jpg", big, "image/jpeg"), 0)
        ok = JPG + b"0" * (8 * 1024 * 1024 - len(JPG))
        self.assertEqual(self.one("post", "a.jpg", ok, "image/jpeg"), 1)

    def test_duration_limits_per_kind(self):
        self.assertEqual(self.one("story", "s.mp4", clip(61), "video/mp4"), 0)       # story max 60 s
        self.assertEqual(self.one("story", "s.mp4", clip(59), "video/mp4"), 1)
        r, _ = self.post("carousel", [SimpleUploadedFile("a.mp4", clip(95), content_type="video/mp4"), SimpleUploadedFile("b.mp4", clip(5), content_type="video/mp4")])
        self.assertEqual(ScheduledPost.objects.filter(type="carousel").count(), 0)       # carousel video max ~90 s
        r, _ = self.post("carousel", [SimpleUploadedFile("a.mp4", clip(80), content_type="video/mp4"), SimpleUploadedFile("b.mp4", clip(5), content_type="video/mp4")])
        self.assertEqual(ScheduledPost.objects.filter(type="carousel").count(), 1)

    def test_reel_allows_long_video_and_removes_nothing(self):
        self.assertEqual(self.one("reel", "r.mp4", clip(100), "video/mp4"), 1)       # >90 s is fine for a reel (limit 15 min)

    def test_rejected_file_leaves_nothing_on_disk(self):
        with self.settings(MEDIA_ROOT=tempfile.mkdtemp()) as _:
            from django.conf import settings
            self.one("story", "s.mp4", clip(61), "video/mp4")
            self.assertEqual(os.listdir(settings.MEDIA_ROOT), [])

    def test_page_shows_zernio_numbers_not_100mb(self):
        h = self.client.get("/posts/new/").content.decode()
        self.assertNotIn("۱۰۰ مگابایت برای هر فایل", h)
        for k in ("۸ مگابایت", "۳۰۰ مگابایت", "۱۰۰ مگابایت و ۶۰ ثانیه", "۱۵ دقیقه", "۹۰ ثانیه"):
            self.assertIn(k, h, k)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class Cover(TestCase):
    setUp = Schedule.setUp

    def go(self, kind, cover=None, thumb_s="", extra=None):
        due = (timezone.localtime() + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
        d = dict(kind=kind, accounts=self.ig.id, caption="c", due_at=due, thumb_s=thumb_s,
                 media=SimpleUploadedFile("a.mp4", MP4, content_type="video/mp4"))
        if cover:
            d["cover"] = cover
        with mock.patch("channels_.zernio.create_post", return_value={"id": "z"}) as cp:
            self.client.post("/posts/new/", d)
        return cp

    def test_cover_goes_to_instagramThumbnail_for_reel_and_trial(self):
        for k in ("reel", "trial"):
            cp = self.go(k, SimpleUploadedFile("c.jpg", JPG, content_type="image/jpeg"))
            o = cp.call_args[1]["platforms"][0]["platformSpecificData"]
            self.assertTrue(o["instagramThumbnail"].startswith("http") and o["instagramThumbnail"].endswith(".jpg"), k)
            self.assertNotIn("thumbOffset", o)
        self.assertIn("trialParams", o)

    def test_frame_second_becomes_thumbOffset_ms(self):
        cp = self.go("reel", thumb_s="12")
        self.assertEqual(cp.call_args[1]["platforms"][0]["platformSpecificData"]["thumbOffset"], 12000)

    def test_bad_cover_rejected_and_nothing_saved(self):
        self.go("reel", SimpleUploadedFile("c.gif", b"GIF89a" + b"0" * 30, content_type="image/gif"))
        self.assertEqual(ScheduledPost.objects.count(), 0)

    def test_no_publish_to_main_button_and_strategy_shown_in_trial_list(self):
        h = self.client.get("/posts/new/").content.decode()
        self.assertNotIn("graduation", h)
        self.assertNotIn("صفحه اصلی", h)
        self.go("trial")
        self.assertContains(self.client.get("/posts/?type=trial"), "ارتقای خودکار")
        self.assertNotContains(self.client.get("/posts/?type=trial"), "صفحه اصلی")
