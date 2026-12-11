import re
import shutil
import subprocess
from pathlib import Path
from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
GUIDES = ["AGENTS.md", "AGENTS.en.md", "AGENTS.fa.md"]
READ_ONLY = re.compile(r"\b(rm|mv|cp|sed -i|tee|chmod|chown|docker (compose )?(build|down|rm|volume|system)|git (commit|push|reset|checkout|pull)|manage\.py (migrate|makemigrations|collectstatic|flush|shell -c .*(save|delete|update|create)))\b")


class OperatorGuides(SimpleTestCase):
    def test_guides_exist_and_forbid_touching_code(self):
        for g in GUIDES:
            self.assertTrue((ROOT / g).exists(), g)
        for g in ("AGENTS.en.md", "AGENTS.fa.md"):
            s = (ROOT / g).read_text(encoding="utf8")
            self.assertIn("direct-panel health", s)
            self.assertIn("docker compose build", s)   # listed under what is forbidden
            self.assertRegex(s, r"428")                # the WhatsApp datacenter-IP trap is documented

    def test_no_secret_or_real_server_detail_in_guides(self):
        bad = re.compile(r"(sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{10,}|\b\d{1,3}(\.\d{1,3}){3}\b|[A-Za-z0-9]{32,})")
        public_dns = {"8.8.8.8", "1.1.1.1"}
        for g in GUIDES:
            for m in bad.finditer((ROOT / g).read_text(encoding="utf8")):
                if m.group(0) in public_dns:
                    continue
                self.fail(f"{g}: suspicious string {m.group(0)[:12]}")

    def test_health_command_is_read_only(self):
        body = (ROOT / "deploy/panel.sh").read_text(encoding="utf8")
        fn = body[body.index("cmd_health()"):body.index("cmd_logs()")]
        self.assertIsNone(READ_ONLY.search(fn), READ_ONLY.search(fn))
        code = "\n".join(l for l in fn.splitlines() if not l.lstrip().startswith("cmd_health"))   # the header comment may say "no secrets"
        for secret in ("SECRET", "TOKEN", "PASSWORD", "FERNET", "cat .env", "envv SECRET", ".update/cfg"):
            self.assertNotIn(secret, code.replace("envv PUBLIC_URL", ""), secret)

    def test_panel_script_is_valid_shell(self):
        if shutil.which("bash"):
            self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "deploy/panel.sh")]).returncode, 0)
