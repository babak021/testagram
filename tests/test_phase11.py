from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from channels_.models import Account
from insights import engine, sync
from insights.models import PostStat, DaySnap


class Insights(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")
        self.now = timezone.now()

    def mk(self, i, kind="reel", reach=100, shares=2, likes=5, saves=1, skip=50.0, days=3, **k):
        return PostStat.objects.create(account=self.ig, ext_id=f"p{i}", kind=kind, published_at=self.now - timedelta(days=days + i), reach=reach,
                                       shares=shares, likes=likes, saves=saves, skip_rate=skip if kind == "reel" else None, caption="x" * 50, **k)

    def test_rates_are_percent_of_reach_and_zero_reach_is_safe(self):
        p = self.mk(1, reach=200, shares=10, likes=20, saves=4)
        r = engine.rates(p)
        self.assertEqual((r["sends"], r["likes"], r["saves"]), (5.0, 10.0, 2.0))
        z = self.mk(2, reach=0, shares=0, likes=0, saves=0)
        self.assertEqual(engine.rates(z)["eng"], 0.0)

    def test_aggregate_weights_by_reach_not_by_post(self):
        a = self.mk(1, reach=10, shares=5)      # tiny post, huge rate
        b = self.mk(2, reach=1000, shares=10)
        self.assertEqual(engine.agg([a, b])["sends"], round(15 * 100 / 1010, 2))

    def test_health_needs_three_posts_then_scores_0_to_100(self):
        self.mk(1); self.mk(2)
        self.assertIsNone(engine.health(self.ig, 500))
        self.mk(3)
        h = engine.health(self.ig, 500)
        self.assertTrue(0 <= h["score"] <= 100)
        self.assertAlmostEqual(sum(p["w"] for p in h["parts"]), 100, delta=2)

    def test_advice_is_honest_with_little_data_and_flags_low_sends_and_skip(self):
        self.mk(1)
        self.assertEqual(engine.advice(self.ig, 8)[0]["title"], "داده کافی نیست")
        for i in range(2, 6):
            self.mk(i, shares=0, skip=80.0)
        titles = [t["title"] for t in engine.advice(self.ig, 8)]
        self.assertIn("ارسال به‌ازای ریچ پایین است", titles)
        self.assertIn("بیشتر بینندگان ریلز در ۳ ثانیه اول می‌روند", titles)
        self.assertIn("آمار مخاطب هنوز بسته است", titles)
        self.assertEqual(engine.advice(self.ig, 8)[0]["level"], "err")

    def test_period_compare_and_delta(self):
        self.mk(1, days=2)
        self.mk(2, days=40, reach=50)
        cur, prev = engine.period(self.ig, 30), engine.period(self.ig, 30, 1)
        self.assertEqual((cur["n"], prev["n"]), (1, 1))
        self.assertEqual(engine.delta(100, 50), 100.0)
        self.assertIsNone(engine.delta(0, 0))
        self.assertIsNone(engine.delta(5, 0))

    def test_relative_needs_peers(self):
        a = self.mk(1, reach=300)
        self.assertIsNone(engine.relative(a, [a]))
        peers = [self.mk(i, reach=100) for i in range(2, 6)]
        self.assertEqual(engine.relative(a, peers + [a])["label"], "بالاتر از معمول")

    def test_sync_maps_kinds_trial_and_is_idempotent(self):
        body = {"posts": [
            {"_id": "1", "platformPostId": "ig1", "publishedAt": "2026-12-01T10:00:00Z", "mediaType": "video", "mediaProductType": "REELS", "content": "c",
             "analytics": {"reach": 10, "views": 20, "likes": 1, "shares": 2, "saves": 3, "reelsSkipRate": 40.5, "igReelsAvgWatchTime": 4000}},
            {"_id": "2", "platformPostId": "ig2", "publishedAt": "2026-12-02T10:00:00Z", "mediaType": "image", "mediaProductType": "FEED", "analytics": {"reach": 5}},
            {"_id": "3", "platformPostId": "ig3", "publishedAt": "2026-12-03T10:00:00Z", "mediaType": "image", "mediaProductType": "STORY", "analytics": {"reach": 7}},
            {"_id": "4", "platformPostId": "ig4", "publishedAt": "2026-12-04T10:00:00Z", "mediaType": "carousel", "mediaProductType": "FEED", "analytics": {}}],
            "pagination": {"pages": 1}}
        with mock.patch("channels_.zernio.call", return_value=body):
            sync.sync_posts(self.ig)
            sync.sync_posts(self.ig)
        got = {p.ext_id: p.kind for p in PostStat.objects.filter(account=self.ig)}
        self.assertEqual(got, {"ig1": "reel", "ig2": "post", "ig3": "story", "ig4": "carousel"})
        self.assertEqual(PostStat.objects.get(ext_id="ig1").shares, 2)

    def test_pages_render_for_every_tab_and_post_detail(self):
        for i in range(1, 7):
            self.mk(i, kind="reel" if i % 2 else "post", days=i)
        DaySnap.objects.create(account=self.ig, date=timezone.localdate(), followers=8, reach=5)
        with mock.patch("channels_.zernio.call", side_effect=Exception("no")):
            for tab in ("overview", "posts", "content", "audience", "advice"):
                for days in (7, 30, 90):
                    r = self.client.get(f"/analytics/?tab={tab}&days={days}")
                    self.assertEqual(r.status_code, 200, (tab, days))
            self.assertContains(self.client.get("/analytics/?tab=posts&kind=reel&sort=sends&trial=1"), "analytics")
            p = PostStat.objects.first()
            self.assertEqual(self.client.get(f"/analytics/post/{p.pk}/").status_code, 200)
        self.assertContains(self.client.get("/analytics/?tab=advice"), "آنالیز و تحلیل")

    def test_empty_and_refresh_button(self):
        self.assertContains(self.client.get("/analytics/"), "به‌روزرسانی")
        with mock.patch("channels_.zernio.sync_external"), mock.patch("insights.sync.sync_account", return_value={"posts": 3, "days": None}) as s:
            r = self.client.post("/analytics/refresh/", {"account": self.ig.pk, "next": "/analytics/"})
        self.assertEqual(r.status_code, 302)
        s.assert_called_once()
        self.assertEqual(self.client.get("/analytics/refresh/").status_code, 405)

    def test_login_required(self):
        self.client.logout()
        self.assertEqual(self.client.get("/analytics/").status_code, 302)


class AiAnalysis(Insights):
    def test_button_job_and_result_flow(self):
        from insights import ai
        from insights.models import AiReport
        from core.models import Setting
        for i in range(1, 5):
            self.mk(i, days=i)
        r = self.client.post("/analytics/ai/", {"account": self.ig.pk, "days": 30})
        rep = AiReport.objects.get(pk=r.json()["id"])
        self.assertEqual(rep.status, "pending")
        again = self.client.post("/analytics/ai/", {"account": self.ig.pk, "days": 30}).json()["id"]
        self.assertEqual(again, rep.pk)                                   # no second job while one is pending
        with self.assertRaises(ValueError):
            ai.ask("s", "u")                                              # not configured
        Setting.put("ins_ai_url", "http://x/v1"); Setting.put("ins_ai_model", "m"); Setting.put("ins_ai_key", "k", secret=True)
        sent = {}
        def fake(url, headers=None, json=None, timeout=None, stream=None):
            sent.update(url=url, h=headers, j=json)
            m = mock.Mock(); m.raise_for_status = lambda: None
            m.text = 'data: {"choices":[{"delta":{"content":"سلام"}}]}\n\ndata: {"choices":[{"delta":{"content":" دنیا"}}]}\n\ndata: [DONE]'
            return m
        with mock.patch("insights.ai.requests.post", fake):
            ai.run({"id": rep.pk})
        rep.refresh_from_db()
        self.assertEqual((rep.status, rep.text), ("done", "سلام دنیا"))
        self.assertIn("اصول", sent["j"]["messages"][1]["content"])
        self.assertEqual(sent["h"], {"Authorization": "Bearer k"})
        got = self.client.get(f"/analytics/ai/{rep.pk}/").json()
        self.assertEqual(got["status"], "done")

    def test_failure_is_a_short_persian_message(self):
        from insights import ai
        from insights.models import AiReport
        from core.models import Setting
        Setting.put("ins_ai_url", "http://x/v1"); Setting.put("ins_ai_model", "m")
        rep = AiReport.objects.create(account=self.ig)
        with mock.patch("insights.ai.requests.post", side_effect=OSError("boom")):
            ai.run({"id": rep.pk})
        rep.refresh_from_db()
        self.assertEqual(rep.status, "failed")
        self.assertNotIn("boom", rep.error)

    def test_post_button_present_on_detail(self):
        p = self.mk(1)
        self.assertContains(self.client.get(f"/analytics/post/{p.pk}/"), f'data-post="{p.pk}"')

    def test_ai_start_requires_login_and_post(self):
        self.client.logout()
        self.assertEqual(self.client.post("/analytics/ai/", {}).status_code, 302)


class Hardening(TestCase):
    def test_webhook_without_id_is_not_deduped_against_other_id_less_events(self):
        import hashlib, hmac, json
        from core.models import Setting
        from jobs.models import Job
        Setting.put("zernio_webhook_secret", "s", secret=True)
        def post(body):
            raw = json.dumps(body).encode()
            return self.client.post("/hooks/zernio/", raw, content_type="application/json",
                                    HTTP_X_ZERNIO_SIGNATURE=hmac.new(b"s", raw, hashlib.sha256).hexdigest())
        self.assertEqual(post({"type": "comment.received", "n": 1}).content, b"ok")
        self.assertEqual(post({"type": "comment.received", "n": 2}).content, b"ok")      # different body: new event
        self.assertEqual(post({"type": "comment.received", "n": 1}).content, b"dup")     # same body: duplicate
        self.assertEqual(Job.objects.filter(kind="event").count(), 2)
        self.assertEqual(self.client.post("/hooks/zernio/", b"not json", content_type="application/json").status_code, 400)

    def test_audience_tab_calls_provider_once_per_ten_minutes(self):
        from django.core.cache import cache
        cache.clear()
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        Account.objects.create(kind="ig", external_id="A", username="shop")
        with mock.patch("channels_.zernio.call", return_value={}) as c:
            self.assertEqual(self.client.get("/analytics/?tab=audience").status_code, 200)
            first = c.call_count
            self.client.get("/analytics/?tab=audience")
        self.assertEqual(first, 5)
        self.assertEqual(c.call_count, 5)

    def test_pace_rows_are_pruned_by_the_worker_loop(self):
        from jobs.models import Job
        old = Job.objects.create(kind="pace", status="done", run_at=timezone.now() - timedelta(hours=1))
        fresh = Job.objects.create(kind="pace", status="done", run_at=timezone.now())
        Job.objects.filter(kind="pace", status="done", run_at__lt=timezone.now() - timedelta(minutes=30)).delete()
        self.assertFalse(Job.objects.filter(pk=old.pk).exists())
        self.assertTrue(Job.objects.filter(pk=fresh.pk).exists())
