from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from automation.models import Rule
from channels_ import zernio
from channels_.models import Account
from insights import sync
from insights.models import PostStat


class DeleteAndGone(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="IG", username="shop")

    def test_delete_button_removes_rule_and_returns_to_its_type_list(self):
        r = Rule.objects.create(account=self.ig, name="قیمت", trigger="story_reply", messages=["x"])
        page = self.client.get("/rules/?type=story").content.decode()
        self.assertIn(f"/rules/{r.pk}/delete/", page)
        resp = self.client.post(f"/rules/{r.pk}/delete/", {"type": "story"})
        self.assertEqual(resp["Location"], "/rules/?type=story")
        self.assertFalse(Rule.objects.filter(pk=r.pk).exists())
        self.assertEqual(self.client.get(f"/rules/{r.pk}/delete/").status_code, 405)    # GET never deletes

    def test_gone_flags(self):
        for p in ({"isDeleted": True}, {"archived": True}, {"status": "Archived"}, {"hidden": True}):
            self.assertTrue(zernio.gone(p))
        self.assertFalse(zernio.gone({"status": "published"}))

    def test_sync_drops_posts_instagram_no_longer_lists(self):
        now = timezone.now()
        for pid in ("keep", "arch", "del"):
            PostStat.objects.create(account=self.ig, ext_id=pid, kind="post", published_at=now - timedelta(days=3))
        api = {"posts": [{"platformPostId": "keep", "publishedAt": now.isoformat(), "analytics": {}},
                         {"platformPostId": "arch", "publishedAt": now.isoformat(), "isArchived": True, "analytics": {}}],
               "pagination": {"pages": 1}}
        with mock.patch("insights.sync.zernio.call", return_value=api):
            sync.sync_posts(self.ig)
        self.assertEqual(set(PostStat.objects.values_list("ext_id", flat=True)), {"keep"})

    def test_empty_listing_never_wipes_history(self):
        PostStat.objects.create(account=self.ig, ext_id="old", kind="post", published_at=timezone.now() - timedelta(days=3))
        with mock.patch("insights.sync.zernio.call", return_value={"posts": [], "pagination": {"pages": 1}}):
            sync.sync_posts(self.ig)
        self.assertEqual(PostStat.objects.count(), 1)
