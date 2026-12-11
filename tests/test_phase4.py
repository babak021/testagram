from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase
from automation.models import Rule
from channels_.models import Account

ROWS = [
    {"id": "p1", "kind": "post", "trial": False, "status": "published", "title": "a", "thumb": "", "url": "", "at": "2026-10-02"},
    {"id": "r1", "kind": "reel", "trial": True, "status": "scheduled", "title": "b", "thumb": "", "url": "", "at": "2026-10-03"},
]


class Posts(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p")
        self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="A", username="shop")

    def data(self, rows=None):
        with mock.patch("channels_.zernio.content", return_value=[dict(x) for x in (rows or ROWS)]):
            return self.client.get(f"/rules/posts/{self.ig.pk}/data/").json()

    def test_pages_and_both_sections_linked(self):
        r = self.client.get("/rules/posts/")
        self.assertContains(r, "<span>پست‌ها</span>")
        self.assertContains(r, "پست‌های کمپین‌دار")
        r = self.client.get("/rules/?type=post")
        self.assertContains(r, "<span>پست‌ها</span>")
        self.assertContains(r, 'href="/rules/posts/"')

    def test_campaign_attached_to_its_post_only(self):
        Rule.objects.create(account=self.ig, name="k", trigger="comment", media_id="p1", messages=["x"], hits=3)
        Rule.objects.create(account=self.ig, name="dm", trigger="dm", messages=["x"])
        rows = {x["id"]: x for x in self.data()["rows"]}
        self.assertEqual([r["name"] for r in rows["p1"]["rules"]], ["k"])
        self.assertEqual(rows["r1"]["rules"], [])

    def test_unlisted_post_shown_only_while_instagram_still_has_it(self):
        from django.utils import timezone
        from insights.models import PostStat
        Rule.objects.create(account=self.ig, name="k", trigger="comment", media_id="zzz", messages=["x"])
        self.assertNotIn("zzz", [x["id"] for x in self.data()["rows"]])           # deleted/archived: gone from the grid
        PostStat.objects.create(account=self.ig, ext_id="zzz", kind="post", published_at=timezone.now())
        self.assertIn("zzz", [x["id"] for x in self.data()["rows"]])              # old but still public: kept

    def test_trial_and_scheduled_flags_kept(self):
        r = {x["id"]: x for x in self.data()["rows"]}["r1"]
        self.assertTrue(r["trial"])
        self.assertEqual(r["status"], "scheduled")

    def test_zernio_error_is_reported_not_500(self):
        with mock.patch("channels_.zernio.content", side_effect=RuntimeError("boom")):
            j = self.client.get(f"/rules/posts/{self.ig.pk}/data/").json()
        self.assertEqual((j["rows"], "boom" in j["error"]), ([], True))

    def test_new_campaign_prefilled_from_post(self):
        r = self.client.get(f"/rules/new/?type=post&account={self.ig.pk}&media_id=p1")
        self.assertContains(r, 'value="p1"')

    def test_picker_list_contains_reels_and_posts(self):
        with mock.patch("channels_.zernio.content", return_value=[dict(x) for x in ROWS]):
            j = self.client.get(f"/rules/content/{self.ig.pk}/?kind=post").json()
        self.assertEqual({x["id"] for x in j["rows"]}, {"p1", "r1"})
