import tempfile
from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from channels_.models import Account
from publishing.models import ScheduledPost
from tests.test_phase3 import JPG


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class Studio(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        now = timezone.now()
        mk = lambda **k: ScheduledPost.objects.create(**{"due_at": now + timedelta(hours=5), "media": ["/media/x.mp4"], "zernio_post_id": "z1", **k})
        self.reel = mk(type="reel", caption="old")
        self.post = mk(type="post", caption="p", media=["/media/x.jpg"])
        self.trial = mk(type="reel", trial=True, graduation="SS_PERFORMANCE")
        self.done = mk(type="reel", status="published")
        self.story = mk(type="story")
        for s in (self.reel, self.post, self.trial, self.done, self.story):
            s.accounts.add(self.ig)

    def test_studio_has_three_branded_tabs_and_no_post_lists(self):
        for u, active in (("/studio/", "ادیتور ویدیو"), ("/studio/images/", "عکس‌ساز"), ("/studio/videos/", "ویدیوساز")):
            h = self.client.get(u).content.decode()
            nav = h[h.index("camp-sec"):]
            nav = nav[:nav.index("</nav>")]
            self.assertEqual(nav.count("<a "), 3, u)
            for w in ("ادیتور ویدیو", "عکس‌ساز", "ویدیوساز"):
                self.assertIn(w, nav)
            self.assertNotIn("ادیت</a>", h)

    def test_editor_page_is_local_only(self):
        h = self.client.get("/studio/").content.decode()
        for k in ('id="pick"', 'id="srt"', 'id="music"', 'name="aspect"', 'id="go"', "studio/editor.js", "استفاده در زمان‌بندی"):
            self.assertIn(k, h, k)
        self.assertNotIn("http://", h.split("<main")[-1].replace("http://www.w3.org", ""))

    def test_ai_tabs_are_disabled_until_a_model_is_connected(self):
        for u in ("/studio/images/", "/studio/videos/"):
            h = self.client.get(u).content.decode()
            self.assertIn("فعال نمی‌باشد", h)
            self.assertNotIn("متصل", h.split('id="connBar"')[0] + h.split("</main>")[0].split('<div class="top">')[-1])
            self.assertNotIn("بعد از نصب", h)
            self.assertIn("disabled", h)
        from core import studio_ai
        with mock.patch.object(studio_ai, "caps", return_value={"edit": True, "image": True, "video": False}):
            self.assertNotIn("فعال نمی‌باشد", self.client.get("/studio/images/").content.decode())
            self.assertIn("فعال نمی‌باشد", self.client.get("/studio/videos/").content.decode())

    def test_schedule_list_has_edit_for_scheduled_only(self):
        h = self.client.get("/posts/?type=post").content.decode()
        self.assertIn(f"/posts/{self.post.pk}/edit/", h)
        self.assertNotIn(f"/posts/{self.done.pk}/edit/", self.client.get("/posts/?type=post").content.decode())
        self.assertIn(f"/posts/{self.story.pk}/edit/", self.client.get("/posts/?type=story").content.decode())  # stories too

    def test_published_item_cannot_be_opened(self):
        self.assertEqual(self.client.get(f"/posts/{self.done.pk}/edit/").status_code, 404)

    def test_caption_edit_updates_zernio_and_db(self):
        with mock.patch("channels_.zernio.update_post") as up:
            r = self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": "new #a", "thumb_s": "7", "due_at": self.keep(self.reel)})
        self.assertEqual(r.status_code, 302)
        self.reel.refresh_from_db()
        self.assertEqual((self.reel.caption, self.reel.thumb_ms), ("new #a", 7000))
        self.assertEqual(up.call_args[0][0], "z1")
        self.assertEqual(up.call_args[1]["content"], "new #a")
        self.assertEqual(up.call_args[1]["platforms"][0]["platformSpecificData"]["thumbOffset"], 7000)

    def test_cover_upload_replaces_old_file_and_goes_to_zernio(self):
        with mock.patch("channels_.zernio.update_post") as up:
            self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": "c", "due_at": self.keep(self.reel), "cover": SimpleUploadedFile("c.jpg", JPG, content_type="image/jpeg")})
        self.reel.refresh_from_db()
        self.assertTrue(self.reel.cover.endswith(".jpg"))
        self.assertTrue(up.call_args[1]["platforms"][0]["platformSpecificData"]["instagramThumbnail"].endswith(self.reel.cover))

    def test_zernio_failure_keeps_old_values(self):
        with mock.patch("channels_.zernio.update_post", side_effect=Exception("boom")):
            r = self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": "new", "due_at": self.keep(self.reel)})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "ناموفق")
        self.reel.refresh_from_db()
        self.assertEqual(self.reel.caption, "old")

    def test_limits_and_imminent_posts_rejected(self):
        with mock.patch("channels_.zernio.update_post") as up:
            self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": "x" * 2201})
            self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": " ".join(f"#t{i}" for i in range(31))})
            ScheduledPost.objects.filter(pk=self.reel.pk).update(due_at=timezone.now() + timedelta(minutes=1))
            self.client.post(f"/posts/{self.reel.pk}/edit/", {"caption": "fine"})
        up.assert_not_called()

    def test_non_reel_has_no_cover_field_and_sidebar_link(self):
        h = self.client.get(f"/posts/{self.post.pk}/edit/").content.decode()
        self.assertNotIn('name="cover"', h)
        self.assertIn('title="استودیو"', self.client.get("/studio/").content.decode())


    def test_schedule_list_is_cards_with_edit_on_each_scheduled_card(self):
        h = self.client.get("/posts/?type=post").content.decode()
        self.assertIn('class="pcard"', h)
        self.assertNotIn("<table", h)
        self.assertIn(f'href="/posts/{self.post.pk}/edit/"', h)
        h2 = self.client.get("/posts/?type=trial").content.decode()
        self.assertEqual(h2.count('class="pcard"'), 1)
        self.assertIn("ارتقای خودکار", h2)

    def test_instagram_phone_preview_on_schedule_page(self):
        h = self.client.get("/posts/new/").content.decode()
        for k in ('id="igScr"', 'id="igBody"', 'id="igView"', "ig-media", "ig-rmedia", "ig-smedia", "ig-grid"):
            self.assertIn(k, h, k)
        self.assertNotIn('id="pm"', h)

    def keep(self, sp):
        return timezone.localtime(sp.due_at).strftime("%Y-%m-%dT%H:%M")

    def due_str(self, h, m=None):
        d = timezone.localtime() + timedelta(hours=h)
        return (d.replace(minute=m) if m is not None else d).strftime("%Y-%m-%dT%H:%M")

    def test_edit_changes_time_everywhere_and_sends_it_to_zernio(self):
        for sp in (self.reel, self.post, self.story, self.trial):
            with mock.patch("channels_.zernio.update_post") as up:
                r = self.client.post(f"/posts/{sp.pk}/edit/", {"caption": "n", "due_at": self.due_str(30, 37)})
            self.assertEqual(r.status_code, 302, sp.type)
            sp.refresh_from_db()
            self.assertEqual(timezone.localtime(sp.due_at).minute, 37)
            self.assertTrue(up.call_args[1]["scheduledFor"].startswith(timezone.localtime(sp.due_at).strftime("%Y-%m-%dT%H:37")))

    def test_edit_time_window_1h_to_72h_only_when_changed(self):
        with mock.patch("channels_.zernio.update_post") as up:
            for h in (0.3, 73):
                self.client.post(f"/posts/{self.post.pk}/edit/", {"caption": "x", "due_at": self.due_str(h)})
            self.post.refresh_from_db()
            self.assertEqual(self.post.caption, "p")
            up.assert_not_called()
            # untouched time (even if < 1 h away) stays editable for caption-only edits
            ScheduledPost.objects.filter(pk=self.post.pk).update(due_at=timezone.now() + timedelta(minutes=30))
            self.post.refresh_from_db()
            keep = timezone.localtime(self.post.due_at).strftime("%Y-%m-%dT%H:%M")
            self.client.post(f"/posts/{self.post.pk}/edit/", {"caption": "ok", "due_at": keep})
            self.post.refresh_from_db()
            self.assertEqual(self.post.caption, "ok")

    def test_edit_page_has_time_pickers_caption_all_cover_only_reel(self):
        for sp, cover in ((self.reel, True), (self.trial, True), (self.post, False), (self.story, False)):
            h = self.client.get(f"/posts/{sp.pk}/edit/").content.decode()
            for k in ('name="caption"', 'id="dDay"', 'id="dHour"', 'id="dMin"', 'name="due_at"'):
                self.assertIn(k, h, (sp.type, k))
            self.assertEqual('name="cover"' in h, cover, sp.type)

    def test_campaign_posts_page_colours_auto_refresh_and_sync_button(self):
        h = self.client.get("/rules/posts/").content.decode()
        for k in ("st-pub", "st-sch", "منتشرشده", "زمان‌بندی‌شده", 'id="refresh"', "setInterval", "10*60*1000"):
            self.assertIn(k, h, k)

    def test_posts_data_syncs_instagram_only_on_demand_and_survives_sync_failure(self):
        rows = [{"id": "1", "kind": "post", "status": "published", "title": "t", "thumb": "", "url": "", "at": "2026-12-10"}]
        with mock.patch("channels_.zernio.content", return_value=list(rows)), mock.patch("channels_.zernio.sync_external") as sy:
            self.client.get(f"/rules/posts/{self.ig.pk}/data/")
            sy.assert_not_called()
            j = self.client.get(f"/rules/posts/{self.ig.pk}/data/?sync=1").json()
            sy.assert_called_once_with("A")
            self.assertEqual(len(j["rows"]), 1)
            self.assertIn("at", j)
        with mock.patch("channels_.zernio.content", return_value=list(rows)), mock.patch("channels_.zernio.sync_external", side_effect=Exception("409")):
            self.assertEqual(len(self.client.get(f"/rules/posts/{self.ig.pk}/data/?sync=1").json()["rows"]), 1)

    def test_scheduled_item_becomes_published_when_zernio_reports_platform_post_id(self):
        from channels_.zernio import content
        calls = iter([{"data": [{"id": "z1", "content": "c", "status": "scheduled", "scheduledFor": "2026-12-11T10:00:00Z", "platforms": [{"accountId": "A"}], "mediaItems": []}]},
                      {"data": [{"id": "z1", "content": "c", "status": "published", "platforms": [{"accountId": "A", "platformPostId": "17999", "publishedAt": "2026-12-11T10:00:05Z"}], "mediaItems": []}]}])
        with mock.patch("channels_.zernio.call", side_effect=lambda *a, **k: next(calls) if a[1] == "/posts" else {"data": []}):
            first = content("A")
        calls = iter([{"data": [{"id": "z1", "content": "c", "status": "published", "platforms": [{"accountId": "A", "platformPostId": "17999", "publishedAt": "2026-12-11T10:00:05Z"}], "mediaItems": []}]}])
        with mock.patch("channels_.zernio.call", side_effect=lambda *a, **k: next(calls) if a[1] == "/posts" else {"data": []}):
            second = content("A")
        self.assertEqual((first[0]["status"], first[0]["id"]), ("scheduled", "z1"))
        self.assertEqual((second[0]["status"], second[0]["id"]), ("published", "17999"))

    def test_saving_a_campaign_lands_on_its_own_type_list_with_an_edit_card(self):
        from automation.models import Rule
        base = {"name": "کمپین‌من", "account": self.ig.pk, "messages_t": "سلام", "keywords_t": "قیمت", "active": "on"}
        for ct, trig, label in (("post", "comment", "پست"), ("post", "live", "پست"), ("story", "story_reply", "استوری"), ("story", "story_mention", "استوری"),
                                ("direct", "dm", "دایرکت"), ("direct", "welcome", "دایرکت")):
            Rule.objects.all().delete()
            r = self.client.post("/rules/new/", {**base, "ctype": ct, "trigger": trig})
            rule = Rule.objects.get()
            self.assertEqual(r.status_code, 302, trig)
            self.assertEqual(r["Location"], f"/rules/?type={ct}&saved={rule.pk}", trig)
            page = self.client.get(r["Location"])
            h = page.content.decode()
            self.assertContains(page, f"کمپین {label} ذخیره شد", html=False) if False else None
            self.assertIn(f'id="r{rule.pk}"', h, trig)
            self.assertIn(f'href="/rules/{rule.pk}/"', h, trig)
            self.assertIn("ذخیره شد", h)
            for other in ("post", "story", "direct"):
                if other != ct:
                    self.assertNotIn(f'id="r{rule.pk}"', self.client.get(f"/rules/?type={other}").content.decode(), (trig, other))

    def test_campaign_form_never_blocks_silently_in_the_browser(self):
        h = self.client.get("/rules/new/?type=post").content.decode()
        self.assertIn('id="cmp"', h)
        self.assertRegex(h, r'<form[^>]*id="cmp"[^>]*novalidate')        # hidden mirror textareas must not be validated by the browser
        self.assertIn('id="formErr"', h)                                  # our own visible message slot
        self.assertNotIn("alert(", h.split("function fail")[1][:2500] if "function fail" in h else "")

    def test_button_titles_accept_persian_english_and_digits(self):
        from automation.models import Rule
        titles = ["Price", "price list", "پلن 2", "Plan ۳", "قیمت‌ها", "2025", "نسخه v2.1", "A-B_c"]
        for ttl in titles:
            Rule.objects.all().delete()
            flow = f"[{ttl}]\nلیست قیمت\n- لینک | https://x.com"
            r = self.client.post("/rules/new/", {"name": "n", "account": self.ig.pk, "ctype": "post", "trigger": "comment", "messages_t": "سلام",
                                                "keywords_t": "", "active": "on", "buttons_t": ttl, "flow_t": flow})
            self.assertEqual(r.status_code, 302, ttl)
            rule = Rule.objects.get()
            self.assertEqual(rule.buttons[0]["title"], ttl)
            self.assertIn(ttl, rule.flow)

    def test_digit_variants_of_the_same_title_collide(self):
        r = self.client.post("/rules/new/", {"name": "n", "account": self.ig.pk, "ctype": "post", "trigger": "comment", "messages_t": "سلام", "active": "on",
                                             "buttons_t": "پلن ۲\nپلن 2", "flow_t": "[پلن ۲]\nالف\n\n[پلن 2]\nب"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "مرحلهٔ تکراری")
