import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
import unittest
from django.test import TestCase, SimpleTestCase, override_settings
from automation.models import Rule
from channels_.models import Account
from core import portable, updater


def rule(acc, **kw):
    base = dict(account=acc, name="قیمت", trigger="dm", keywords=["قیمت"], messages=["سلام {{name}}"], buttons=[{"title": "لیست", "payload": "لیست"}],
                flow={"لیست": {"text": "این لیست", "buttons": [{"title": "سایت", "url": "https://example.com"}]}}, reminders=["یادآوری"], active=True)
    base.update(kw)
    return Rule.objects.create(**base)


class Backup(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.ig = Account.objects.create(kind="ig", external_id="1", username="shop")

    def roundtrip(self, **kw):
        r = rule(self.ig, **kw)
        data = json.loads(self.client.post("/settings/", {"act": "camp_export", "ids": [r.pk]}).content)
        r.delete()
        return data

    def post(self, data, **extra):
        f = SimpleUploadedFile("c.json", json.dumps(data).encode() if not isinstance(data, bytes) else data)
        return self.client.post("/settings/?tab=backup", {"act": "camp_import", "file": f, **extra}, follow=True)

    def test_export_import_roundtrip_keeps_everything_and_comes_in_off(self):
        data = self.roundtrip()
        self.assertEqual((data["format"], len(data["campaigns"])), ("direct-campaigns", 1))
        self.assertNotIn("secret", json.dumps(data)); self.assertNotIn("external_id", json.dumps(data))
        self.post(data)
        r = Rule.objects.get()
        self.assertEqual((r.name, r.keywords, r.messages, r.buttons, r.flow, r.reminders, r.active), ("قیمت", ["قیمت"], ["سلام {{name}}"], data["campaigns"][0]["buttons"], data["campaigns"][0]["flow"], ["یادآوری"], False))
        self.post(data)                                                             # same file again: no duplicates
        self.assertEqual(Rule.objects.count(), 1)
        Rule.objects.all().delete(); self.post(data, activate="1")
        self.assertTrue(Rule.objects.get().active)

    def test_other_panel_other_account_name_still_maps_by_kind(self):
        data = self.roundtrip()
        data["campaigns"][0]["account"]["username"] = "someone_else"
        self.post(data); self.assertEqual(Rule.objects.get().account, self.ig)
        Rule.objects.all().delete()
        data["campaigns"][0]["account"]["kind"] = "tg"
        h = self.post(data).content.decode(); self.assertEqual(Rule.objects.count(), 0); self.assertIn("اکانتی از این نوع", h)

    def test_hostile_files_are_rejected_without_writing(self):
        good = self.roundtrip()["campaigns"][0]
        for bad in (b"not json", b"[]", json.dumps({"format": "x"}).encode(), json.dumps({"format": "direct-campaigns", "version": 9, "campaigns": []}).encode(),
                    json.dumps({"format": "direct-campaigns", "version": 1, "campaigns": "x"}).encode()):
            self.post(bad)
        evil = [{**good, "trigger": "rm -rf"}, {**good, "name": "x" * 500}, {**good, "messages": []}, {**good, "messages": ["a" * 5000]},
                {**good, "buttons": [{"title": "t", "url": "javascript:alert(1)"}]}, {**good, "buttons": [{"title": "t"}] * 9}, {**good, "keywords": "x"},
                {**good, "account": "ig"}, {**good, "flow": {"ghost": {"text": "t", "buttons": []}}}, {**good, "attachment_url": "file:///etc/passwd"}, 5, None, "x"]
        h = self.post({"format": "direct-campaigns", "version": 1, "campaigns": evil}).content.decode()
        self.assertEqual(Rule.objects.count(), 0)
        self.assertIn("هیچ کمپینی اضافه نشد", h)

    def test_ig_only_trigger_and_follow_gate_refused_for_whatsapp(self):
        wa = Account.objects.create(kind="wa", external_id="9@s", username="9")
        base = self.roundtrip()["campaigns"][0]
        self.post({"format": "direct-campaigns", "version": 1, "campaigns": [{**base, "account": {"kind": "wa", "username": ""}, "trigger": "comment"}, {**base, "name": "f", "account": {"kind": "wa", "username": ""}, "require_follow": True}]})
        self.assertEqual(Rule.objects.count(), 0)
        self.post({"format": "direct-campaigns", "version": 1, "campaigns": [{**base, "account": {"kind": "wa", "username": ""}}]})
        self.assertEqual(Rule.objects.get().account, wa)

    def test_post_campaign_without_matching_post_comes_in_off_and_unlinked(self):
        data = self.roundtrip(trigger="comment", media_id="MEDIA1", keywords=[])
        data["campaigns"][0]["account"]["username"] = "other"
        h = self.post(data, activate="1").content.decode()
        r = Rule.objects.get(); self.assertEqual((r.media_id, r.active), ("", False)); self.assertIn("پست مقصد", h)

    def test_voice_in_file_is_validated_not_trusted(self):
        data = self.roundtrip(); data["campaigns"][0]["voice_m4a"] = base64.b64encode(b"this is not audio").decode()
        with tempfile.TemporaryDirectory() as m, override_settings(MEDIA_ROOT=m):
            h = self.post(data).content.decode()
            self.assertEqual(Rule.objects.count(), 1); self.assertFalse(Rule.objects.get().voice); self.assertIn("ویس", h)
            self.assertEqual(os.listdir(os.path.join(m, "voice")) if os.path.isdir(os.path.join(m, "voice")) else [], [])

    def test_export_selection_and_empty(self):
        a, b = rule(self.ig, name="الف"), rule(self.ig, name="ب")
        one = json.loads(self.client.post("/settings/", {"act": "camp_export", "ids": [b.pk]}).content)
        self.assertEqual([c["name"] for c in one["campaigns"]], ["ب"])
        self.assertEqual(len(json.loads(self.client.post("/settings/", {"act": "camp_export"}).content)["campaigns"]), 2)
        self.assertEqual(self.client.get("/settings/?tab=general").status_code, 200)

    def test_big_file_refused(self):
        h = self.post(b"{" + b" " * (portable.MAX_BYTES + 1) + b"}").content.decode()
        self.assertIn("بزرگ‌تر", h)


class UpdaterPanel(TestCase):
    def setUp(self):
        User.objects.create_superuser("a", "", "p"); self.client.login(username="a", password="p")
        self.tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(self.tmp, "inbox"))
        self.ov = override_settings(); updater.IPC = self.tmp

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True); updater.IPC = os.environ.get("UPDATE_DIR", "/srv/update")

    def reqs(self):
        out = []
        for n in os.listdir(os.path.join(self.tmp, "inbox")):
            p = os.path.join(self.tmp, "inbox", n); out.append((json.load(open(p)), oct(os.stat(p).st_mode & 0o777)))
        return out

    def test_only_update_button_and_version_in_general_tab(self):
        json.dump({"repo": "https://github.com/me/panel", "phase": "idle"}, open(os.path.join(self.tmp, "state.json"), "w"))
        h = self.client.get("/settings/?tab=general").content.decode()
        self.assertIn('value="upd_apply"', h); self.assertRegex(h, r"\d+\.\d+\.\d+\.\d+"); self.assertIn('value="camp_export"', h)
        for gone in ('name="repo"', 'name="token"', "upd_check", "upd_rollback", "upd_save", "?tab=update", "?tab=backup"):
            self.assertNotIn(gone, h, gone)
        self.assertEqual(self.client.get("/settings/?tab=update")["Location"], "/settings/?tab=general")

    def test_apply_needs_repo_never_overlaps_and_ignores_old_actions(self):
        self.client.post("/settings/", {"act": "upd_apply"}); self.assertEqual(self.reqs(), [])
        json.dump({"repo": "https://github.com/me/panel", "phase": "idle"}, open(os.path.join(self.tmp, "state.json"), "w"))
        for act in ("upd_save", "upd_check", "upd_rollback"):
            self.client.post("/settings/", {"act": act, "repo": "https://github.com/x/y"})
        self.assertEqual(self.reqs(), [])
        self.client.post("/settings/", {"act": "upd_apply"}); (r, mode), = self.reqs(); self.assertEqual((r["action"], mode), ("apply", "0o600"))
        json.dump({"repo": "https://github.com/me/panel", "phase": "building"}, open(os.path.join(self.tmp, "state.json"), "w"))
        self.client.post("/settings/", {"act": "upd_apply"}); self.assertEqual(len(self.reqs()), 1)

    def test_state_never_leaks_token(self):
        json.dump({"repo": "https://github.com/me/panel", "phase": "done", "has_token": True, "token": "SECRET123456", "log": ["x"]}, open(os.path.join(self.tmp, "state.json"), "w"))
        self.assertNotIn("SECRET123456", self.client.get("/settings/?tab=general").content.decode())
        self.assertNotIn("SECRET123456", self.client.get("/settings/update/state/").content.decode())
        self.client.logout(); self.assertEqual(self.client.get("/settings/update/state/").status_code, 302)


@unittest.skipUnless(shutil.which("git") and shutil.which("rsync"), "host tool: runs where git+rsync exist (see deploy/install-updater.sh)")
class HostUpdater(SimpleTestCase):
    """deploy/update.py against a real git repo, with docker steps switched off."""
    def sh(self, *a, cwd=None):
        return subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        self.t = tempfile.mkdtemp(); self.upstream, self.root = os.path.join(self.t, "up"), os.path.join(self.t, "root")
        os.makedirs(self.upstream); os.makedirs(self.root)
        repo = "/app" if os.path.isfile("/app/deploy/update.py") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.script = os.path.join(repo, "deploy", "update.py")
        for rel, txt in {"VERSION": "5.0.0.1", "manage.py": "v1", "docker-compose.yml": "x", "Dockerfile": "x", "requirements.txt": "x", "deploy/update.py": "x", "direct/settings.py": "x", "app.txt": "one"}.items():
            for base in (self.upstream,):
                os.makedirs(os.path.dirname(os.path.join(base, rel)), exist_ok=True); open(os.path.join(base, rel), "w").write(txt)
        self.git = lambda *a, cwd=self.upstream: self.sh("git", "-c", "user.name=t", "-c", "user.email=t@t", *a, cwd=cwd)
        self.git("init", "-q", "-b", "main"); self.git("add", "-A"); self.git("commit", "-qm", "first")
        open(os.path.join(self.root, ".env"), "w").write("SECRET=keepme"); open(os.path.join(self.root, "app.txt"), "w").write("old")
        self.env = {**os.environ, "DIRECT_ROOT": self.root, "DIRECT_UPDATE_NO_DOCKER": "1", "DIRECT_UPDATE_ALLOW_LOCAL": "1"}

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def ask(self, **req):
        ib = os.path.join(self.root, ".update", "ipc", "inbox"); os.makedirs(ib, exist_ok=True)
        json.dump({"id": "t1", **req}, open(os.path.join(ib, "t1.json"), "w"))
        p = subprocess.run([sys.executable, self.script], env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.load(open(os.path.join(self.root, ".update", "ipc", "state.json")))

    def test_apply_updates_files_keeps_env_and_reports_state(self):
        repo = "file://" + self.upstream
        st = self.ask(action="apply", repo=repo, branch="main")
        self.assertEqual((st["phase"], st["ok"]), ("done", True), st)
        self.assertEqual(open(os.path.join(self.root, "app.txt")).read(), "one")
        self.assertEqual(open(os.path.join(self.root, ".env")).read(), "SECRET=keepme")
        self.assertTrue(st["backups"]); self.assertEqual(st["installed"], self.git("rev-parse", "HEAD"))
        st = self.ask(action="apply", repo=repo, branch="main"); self.assertEqual(st["phase"], "uptodate")
        open(os.path.join(self.upstream, "app.txt"), "w").write("two"); self.git("commit", "-qam", "second")
        st = self.ask(action="check", repo=repo, branch="main"); self.assertFalse(st["available"])   # a commit without a VERSION bump is not a release
        open(os.path.join(self.upstream, "VERSION"), "w").write("5.0.0.2"); self.git("commit", "-qam", "release")
        st = self.ask(action="check", repo=repo, branch="main"); self.assertTrue(st["available"]); self.assertEqual(st["remote_version"], "5.0.0.2")
        st = self.ask(action="apply", repo=repo, branch="main"); self.assertEqual(st["phase"], "done", st)
        self.assertEqual(open(os.path.join(self.root, "app.txt")).read(), "two")
        st = self.ask(action="rollback"); self.assertEqual(st["phase"], "done")
        self.assertEqual(open(os.path.join(self.root, "app.txt")).read(), "one")

    def test_incomplete_repo_is_refused_and_nothing_changes(self):
        os.unlink(os.path.join(self.upstream, "Dockerfile")); self.git("commit", "-qam", "broken")
        st = self.ask(action="apply", repo="file://" + self.upstream, branch="main")
        self.assertEqual((st["phase"], st["ok"]), ("failed", False)); self.assertIn("Dockerfile", st["msg"])
        self.assertEqual(open(os.path.join(self.root, "app.txt")).read(), "old")

    def test_hostile_requests_are_ignored(self):
        for bad in ({"action": "apply", "repo": "https://evil.com/a/b", "branch": "main"}, {"action": "apply", "repo": "file:///etc", "branch": "main"},
                    {"action": "apply", "repo": "https://github.com/a/b", "branch": "main;id"}, {"action": "rm", "repo": "", "branch": "main"},
                    {"action": "apply", "repo": "https://github.com/a/b", "branch": "../x"}, {"action": "config", "repo": "", "branch": "main", "token": "a b;c"}):
            st = self.ask(**bad); self.assertEqual(st["phase"], "failed", bad)
        self.assertEqual(open(os.path.join(self.root, "app.txt")).read(), "old")

    def test_token_never_lands_in_state_or_log(self):
        st = self.ask(action="config", repo="https://github.com/a/b", branch="main", token="ghp_SECRETSECRET1234")
        self.assertNotIn("SECRETSECRET", json.dumps(st)); self.assertTrue(st["has_token"])
        cfg = os.path.join(self.root, ".update", "cfg.json"); self.assertEqual(oct(os.stat(cfg).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(os.path.join(self.root, ".update")).st_mode & 0o777), "0o700")
