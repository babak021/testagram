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
        User.objects.create_superuser("a", "", "p"); User.objects.create_user("u", "", "p")
        self.client.login(username="a", password="p")
        self.tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(self.tmp, "inbox"))
        updater.IPC = self.tmp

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
        self.assertIn('value="upd_apply"', h); self.assertRegex(h, r"\d+\.\d+\.\d+"); self.assertIn('value="camp_export"', h)
        for gone in ('name="repo"', 'name="token"', "upd_check", "upd_rollback", "upd_save", "?tab=update", "?tab=backup"):
            self.assertNotIn(gone, h, gone)
        self.assertEqual(self.client.get("/settings/?tab=update")["Location"], "/settings/?tab=general")

    def test_apply_never_overlaps_and_ignores_old_actions(self):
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

    def test_normal_admin_cannot_touch_the_updater(self):
        json.dump({"phase": "idle", "log": ["x"]}, open(os.path.join(self.tmp, "state.json"), "w"))
        self.client.logout(); self.client.login(username="u", password="p")
        for act in ("upd_save", "upd_check", "upd_apply", "upd_rollback"):
            self.client.post("/settings/", {"act": act, "token": "ghp_abcdefgh1234"})
        self.assertEqual(self.reqs(), [])
        self.assertEqual(self.client.get("/settings/update/state/").status_code, 403)
        h = self.client.get("/settings/?tab=general").content.decode()
        self.assertNotIn('value="upd_apply"', h); self.assertNotIn('id="upd"', h)

    def test_request_carries_only_the_allowed_keys(self):
        self.client.post("/settings/", {"act": "upd_apply", "repo": "https://github.com/evil/x", "branch": "dev"})
        (r, mode), = self.reqs()
        self.assertEqual((set(r), r["action"], mode), ({"id", "action", "token", "clear_token", "force"}, "apply", "0o600"))
        self.assertNotIn("SECRET123456", self.client.get("/settings/update/state/").content.decode())
        self.client.logout(); self.assertEqual(self.client.get("/settings/update/state/").status_code, 302)


@unittest.skipUnless(shutil.which("git") and shutil.which("rsync") and shutil.which("ssh-keygen"), "host tool: runs where git+rsync+ssh-keygen exist")
class HostUpdater(SimpleTestCase):
    """deploy/update.py against a real signed git repo, docker steps switched off."""
    def sh(self, *a, cwd=None, env=None):
        return subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()

    def setUp(self):
        self.t = tempfile.mkdtemp(); self.upstream, self.root = os.path.join(self.t, "up"), os.path.join(self.t, "root")
        os.makedirs(self.upstream); os.makedirs(os.path.join(self.root, "deploy"))
        repo = "/app" if os.path.isfile("/app/deploy/update.py") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.script = os.path.join(repo, "deploy", "update.py")
        self.key, self.bad = os.path.join(self.t, "k"), os.path.join(self.t, "evil")
        for k in (self.key, self.bad):
            self.sh("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", k)
        signers = 'r namespaces="git" ' + open(self.key + ".pub").read().split(" ")[0] + " " + open(self.key + ".pub").read().split(" ")[1] + "\n"
        for rel, txt in {"manage.py": "v1", "docker-compose.yml": "x", "Dockerfile": "x", "requirements.txt": "x", "deploy/update.py": "x", "direct/settings.py": "x", "app.txt": "one", "VERSION": "1.0.0", "deploy/allowed_signers": signers}.items():
            os.makedirs(os.path.dirname(os.path.join(self.upstream, rel)), exist_ok=True); open(os.path.join(self.upstream, rel), "w").write(txt)
        open(os.path.join(self.root, "deploy", "allowed_signers"), "w").write(signers)
        self.git = lambda *a: self.sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "gpg.format=ssh", *a, cwd=self.upstream)
        self.git("init", "-q", "-b", "main"); self.git("add", "-A"); self.git("commit", "-qm", "first"); self.release("v1.0.0")
        open(os.path.join(self.root, ".env"), "w").write("SECRET=keepme"); open(os.path.join(self.root, "app.txt"), "w").write("old")
        self.env = {**os.environ, "DIRECT_ROOT": self.root, "DIRECT_UPDATE_NO_DOCKER": "1", "DIRECT_UPDATE_ALLOW_LOCAL": "1",
                    "DIRECT_UPDATE_REPO": "file://" + self.upstream, "DIRECT_PANEL_UID": str(os.getuid())}

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def release(self, tag, key=None, digest=None):
        d = tempfile.mkdtemp(dir=self.t)
        self.sh("sh", "-c", f"git -C {self.upstream} archive HEAD | tar -x -C {d}")
        digest = digest or self.sh(sys.executable, self.script, "digest", d)
        self.git("-c", f"user.signingkey={key or self.key}", "tag", "-s", tag, "-m", "rel", "-m", f"sha256: {digest}")

    def change(self, txt, tag, **kw):
        open(os.path.join(self.upstream, "app.txt"), "w").write(txt); open(os.path.join(self.upstream, "VERSION"), "w").write(tag[1:])
        self.git("commit", "-qam", txt); self.release(tag, **kw)

    def ask(self, name="t1.json", mode=0o600, raw=None, **req):
        ib = os.path.join(self.root, ".update", "ipc", "inbox"); os.makedirs(ib, exist_ok=True)
        p = os.path.join(ib, name); open(p, "w").write(raw if raw is not None else json.dumps({"id": "t1", **req})); os.chmod(p, mode)
        r = subprocess.run([sys.executable, self.script], env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.load(open(os.path.join(self.root, ".update", "ipc", "state.json")))

    def app(self):
        return open(os.path.join(self.root, "app.txt")).read()

    def test_signed_release_installs_keeps_env_checks_and_rolls_back(self):
        st = self.ask(action="apply"); self.assertEqual((st["phase"], st["ok"], st["installed"]), ("done", True, "v1.0.0"), st)
        self.assertEqual((self.app(), open(os.path.join(self.root, ".env")).read()), ("one", "SECRET=keepme"))
        self.assertEqual(self.ask(action="apply")["phase"], "uptodate")
        self.change("two", "v1.1.0")
        self.assertTrue(self.ask(action="check")["available"])
        st = self.ask(action="apply"); self.assertEqual((st["phase"], self.app()), ("done", "two"), st)
        self.assertEqual(self.ask(action="rollback")["phase"], "done"); self.assertEqual(self.app(), "one")

    def test_unsigned_wrong_key_and_bad_checksum_are_refused(self):
        self.ask(action="apply")
        self.change("unsigned", "v1.0.1"); self.git("tag", "-d", "v1.0.1"); self.git("tag", "-a", "v1.0.1", "-m", "sha256: " + "0" * 64)
        st = self.ask(action="apply"); self.assertEqual(st["phase"], "failed", st); self.assertIn("امضا", st["msg"])
        self.change("evil", "v1.0.2", key=self.bad)
        st = self.ask(action="apply"); self.assertEqual(st["phase"], "failed", st); self.assertIn("امضا", st["msg"])
        self.change("tampered", "v1.0.3", digest="f" * 64)
        st = self.ask(action="apply"); self.assertEqual(st["phase"], "failed", st); self.assertIn("SHA-256", st["msg"])
        self.assertEqual(self.app(), "one")

    def test_untagged_commits_are_never_installed(self):
        self.ask(action="apply")
        open(os.path.join(self.upstream, "app.txt"), "w").write("branch-head"); self.git("commit", "-qam", "wip")
        st = self.ask(action="apply", force=True); self.assertEqual(self.app(), "one", st)

    def test_incomplete_release_is_refused_and_nothing_changes(self):
        os.unlink(os.path.join(self.upstream, "Dockerfile")); open(os.path.join(self.upstream, "VERSION"), "w").write("2.0.0"); self.git("commit", "-qam", "broken"); self.release("v2.0.0")
        st = self.ask(action="apply")
        self.assertEqual((st["phase"], st["ok"]), ("failed", False)); self.assertIn("Dockerfile", st["msg"])
        self.assertEqual(self.app(), "old")

    def test_tag_must_match_version_file(self):
        self.ask(action="apply")
        open(os.path.join(self.upstream, "app.txt"), "w").write("mismatch"); self.git("commit", "-qam", "m"); self.release("v1.5.0")   # VERSION still 1.0.0
        st = self.ask(action="apply"); self.assertEqual(st["phase"], "failed", st); self.assertIn("VERSION", st["msg"]); self.assertEqual(self.app(), "one")

    def test_hostile_requests_are_ignored(self):
        for bad in ({"action": "apply", "repo": "https://evil.com/a/b"}, {"action": "apply", "branch": "main;id"}, {"action": "rm"},
                    {"action": "config", "token": "a b;c"}, {"action": "apply", "force": "yes"}, {"action": "apply", "id": "../x"}):
            st = self.ask(**bad); self.assertEqual(st["phase"], "failed", bad)
        self.assertEqual(self.ask(raw="[]")["phase"], "failed")
        self.assertEqual(self.ask(mode=0o644, action="apply")["phase"], "failed")       # sender check: must be a 0600 file
        self.assertEqual(self.app(), "old")

    def test_wrong_owner_is_ignored(self):
        self.env["DIRECT_PANEL_UID"] = str(os.getuid() + 1)
        st = self.ask(action="apply"); self.assertEqual(st["phase"], "failed"); self.assertEqual(self.app(), "old")

    def test_ipc_permissions_and_token_never_in_state(self):
        st = self.ask(action="config", token="ghp_SECRETSECRET1234")
        self.assertNotIn("SECRETSECRET", json.dumps(st)); self.assertTrue(st["has_token"])
        mode = lambda *p: oct(os.stat(os.path.join(self.root, ".update", *p)).st_mode & 0o7777)
        self.assertEqual((mode("cfg.json"), mode(), mode("ipc"), mode("ipc", "inbox"), mode("ipc", "state.json")), ("0o600", "0o700", "0o750", "0o700", "0o640"))


class ComposePolicy(SimpleTestCase):
    def test_policy(self):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("upd", os.path.join(here, "deploy", "update.py")); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        ok = {"services": {"web": {"volumes": [{"type": "bind", "source": os.path.join(m.ROOT, ".update/ipc")}, {"type": "volume", "source": "media"}]}, "caddy": {"cap_add": ["NET_BIND_SERVICE"]}}}
        self.assertEqual(m.compose_policy(ok), [])
        for svc in ({"privileged": True}, {"network_mode": "host"}, {"pid": "host"}, {"cap_add": ["SYS_ADMIN"]}, {"devices": ["/dev/sda"]},
                    {"security_opt": ["seccomp:unconfined"]}, {"volumes": [{"type": "bind", "source": "/"}]}, {"volumes": [{"type": "bind", "source": "/var/run/docker.sock"}]},
                    {"volumes": [{"type": "bind", "source": m.ROOT + "/../etc"}]}):
            self.assertTrue(m.compose_policy({"services": {"x": svc}}), svc)
