"""Crawl: every parameterless GET route must answer without a server error on an EMPTY install (what a new customer sees),
for a superuser and for a limited user; anonymous visitors must never get a page that needs login."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import get_resolver, URLPattern, URLResolver
from django.conf import settings

SKIP = ("logout", "hooks/", "static", "media", settings.ADMIN_PATH, "setup", "connect/", "callback")   # side effects / signed callbacks / admin


def routes(patterns=None, prefix=""):
    for p in patterns or get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from routes(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            r = prefix + str(p.pattern)
            if "<" not in r and "(?P" not in r and not any(s in r for s in SKIP):
                yield "/" + r.lstrip("^").rstrip("$")


class Crawl(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "", "p")
        self.staff = User.objects.create_user("staff", password="p")

    def test_every_route_on_empty_install(self):
        urls = sorted(set(routes()))
        self.assertGreater(len(urls), 25)
        bad = []
        for who, u in (("root", self.root), ("staff", self.staff)):
            self.client.force_login(u)
            for url in urls:
                try:
                    r = self.client.get(url, follow=False)
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{who} {url} raised {type(e).__name__}: {str(e)[:120]}")
                    continue
                if r.status_code >= 500:
                    bad.append(f"{who} {url} -> {r.status_code}")
        self.assertEqual(bad, [])

    def test_every_tab_variant(self):
        self.client.force_login(self.root)
        tabs = {"/settings/": ["general", "admins", "connect", "backup", "update", "bogus"], "/whatsapp/": ["chats", "reply", "bogus"], "/telegram/": ["reply", "connect", "bogus"],
                "/analytics/": ["overview", "posts", "content", "audience", "advice", "bogus"], "/rules/": ["post", "story", "direct", "bogus"], "/posts/": ["post", "story", "trial", "bogus"],
                "/customers/": ["", "?stage=new", "?stage=bogus", "?q=%E0%A6", "?page=999", "?page=x"], "/inbox/": ["", "?q=%00", "?unread=1"]}
        bad = []
        for base, qs in tabs.items():
            for q in qs:
                url = base + ("?tab=" + q if q and not q.startswith("?") else q)
                r = self.client.get(url)
                if r.status_code >= 500:
                    bad.append((url, r.status_code))
        self.assertEqual(bad, [])

    def test_anonymous_never_sees_panel_pages(self):
        leaks = []
        for url in sorted(set(routes())):
            if url.rstrip("/") in ("/login", ""):
                continue
            r = self.client.get(url)
            if r.status_code == 200 and b"id=\"connBar\"" in r.content:
                leaks.append(url)
        self.assertEqual(leaks, [])

    def test_hostile_input_never_500(self):
        self.client.force_login(self.root)
        evil = ["%00", "a%00b", "%FF%FE", "9" * 40, "-1", "1e9", "%E2%80%AE", "' OR 1=1--", "<script>alert(1)</script>", "x" * 5000, "۱۲۳", "%0d%0aSet-Cookie:x=1"]
        bad = []
        for e in evil:
            for u in (f"/inbox/ig/dm/?q={e}", f"/inbox/ig/dm/?sel={e}", f"/telegram/chat/?q={e}", f"/whatsapp/?q={e}", f"/customers/?q={e}&stage={e}&page={e}", f"/rules/?type={e}&saved={e}",
                      f"/posts/?tab={e}", f"/analytics/?days={e}&account={e}&tab={e}", f"/settings/?tab={e}", f"/rules/new/?media_id={e}&account={e}", f"/customers/{e[:9]}/" if e.isdigit() else "/customers/"):
                r = self.client.get(u)
                if r.status_code >= 500:
                    bad.append((u[:70], r.status_code))
        for e in evil:
            for u, data in (("/settings/", {"act": "camp_import", "file": e}), ("/settings/?tab=update", {"act": "upd_save", "repo": e, "branch": e, "token": e}), ("/settings/", {"act": "admin_add", "username": e, "password": e}),
                            ("/rules/new/", {"name": e, "messages_t": e, "keywords_t": e, "buttons_t": e, "flow_t": e}), ("/customers/1/", {"stage": e, "phone": e, "email": e, "tags": e, "follow_at": e})):
                r = self.client.post(u, data)
                if r.status_code >= 500:
                    bad.append((u, e[:12], r.status_code))
        self.assertEqual(bad, [])

    def test_nul_byte_is_400_everywhere(self):
        self.client.force_login(self.root)
        self.assertEqual(self.client.get("/inbox/ig/dm/?q=a%00b").status_code, 400)
        self.assertEqual(self.client.post("/settings/", {"act": "calendar", "calendar": "x\x00"}).status_code, 400)

    def test_inbox_and_whatsapp_deep_links_with_bad_ids_are_404_not_500(self):
        self.client.force_login(self.root)
        for u in ("/inbox/ig/dm/999999/", "/inbox/zz/dm/1/", "/inbox/ig/nope/", "/whatsapp/chat/999999/", "/customers/999999/", "/rules/999999/edit/", "/posts/999999/edit/"):
            self.assertIn(self.client.get(u).status_code, (302, 404), u)
        for u in ("/rules/999999/delete/",):
            self.assertIn(self.client.post(u).status_code, (302, 404, 405), u)
