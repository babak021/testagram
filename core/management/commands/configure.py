import os
import secrets
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from core.models import Setting, Behavior
from core.setup import USERNAME_RE, password_problems
from channels_ import zernio


class Command(BaseCommand):
    help = ("Configure this install (used by the installer, safe to re-run): Zernio key + webhook, analytics model, Telegram bot, "
            "admin user, page name. Secrets are read from the environment (DIRECT_ADMIN_PASSWORD, DIRECT_AI_KEY, DIRECT_TG_TOKEN) so they never show in `ps`.")

    def add_arguments(self, p):
        p.add_argument("--zernio-key", help="omit to use ZERNIO_API_KEY from .env (recommended)")
        p.add_argument("--webhook", action="store_true", help="register the Zernio webhook")
        p.add_argument("--ai-url", help="OpenAI-compatible base URL used for analytics reports, e.g. https://api.openai.com/v1")
        p.add_argument("--ai-model")
        p.add_argument("--ai-key", help="prefer env DIRECT_AI_KEY; omit for gateways that need no key")
        p.add_argument("--llm-url", help="the server's own model for EVERY AI feature (WA/TG replies, analytics, studio), e.g. http://host.docker.internal:20128/v1")
        p.add_argument("--llm-model", help="model or combo name, e.g. Free; key from env DIRECT_LLM_KEY")
        p.add_argument("--studio-url", help="OpenAI-compatible base URL for the Studio model, e.g. http://host.docker.internal:20128/v1")
        p.add_argument("--studio-model", help="model or combo name, e.g. Free; key from env DIRECT_STUDIO_KEY")
        p.add_argument("--tg-token", help="prefer env DIRECT_TG_TOKEN (bot token from @BotFather)")
        p.add_argument("--admin-user")
        p.add_argument("--admin-password", help="prefer env DIRECT_ADMIN_PASSWORD; a random one is printed when omitted")

    def handle(self, *a, zernio_key=None, webhook=False, ai_url=None, ai_model=None, ai_key=None, tg_token=None, 
               admin_user=None, admin_password=None, studio_url=None, studio_model=None, llm_url=None, llm_model=None, **kw):
        Behavior.load()
        ai_key = ai_key or os.environ.get("DIRECT_AI_KEY", "")
        tg_token = tg_token or os.environ.get("DIRECT_TG_TOKEN", "")
        admin_password = admin_password or os.environ.get("DIRECT_ADMIN_PASSWORD", "")
        if ai_url or ai_model:
            if not (ai_url and ai_model and ai_url.startswith(("http://", "https://"))):
                raise CommandError("--ai-url (http/https) and --ai-model are both required")
            Setting.put("ins_ai_url", ai_url.strip())
            Setting.put("ins_ai_model", ai_model.strip())
            if ai_key:
                Setting.put("ins_ai_key", ai_key.strip(), secret=True)
            self.stdout.write("analytics model saved")
        zernio_key = zernio_key or os.environ.get("DIRECT_ZERNIO_KEY", "").strip() or None
        if llm_url or llm_model:
            if not (llm_url and llm_model and llm_url.startswith(("http://", "https://"))):
                raise CommandError("--llm-url (http/https) and --llm-model are both required")
            from core import llm
            Setting.put("llm_url", llm_url.strip()); Setting.put("llm_model", llm_model.strip())
            if os.environ.get("DIRECT_LLM_KEY"):
                Setting.put("llm_key", os.environ["DIRECT_LLM_KEY"].strip(), secret=True)
            try:
                llm.chat("Reply with OK only.", "ping", max_tokens=20, timeout=60)
            except Exception as e:  # noqa: BLE001
                raise CommandError(f"model saved but test call failed: {type(e).__name__}")
            from django.core.cache import cache
            cache.delete("studio_caps")
            self.stdout.write("server model OK")
        if studio_url or studio_model:
            if not (studio_url and studio_model and studio_url.startswith(("http://", "https://"))):
                raise CommandError("--studio-url (http/https) and --studio-model are both required")
            Setting.put("studio_ai_url", studio_url.strip())
            Setting.put("studio_ai_model", studio_model.strip())
            if os.environ.get("DIRECT_STUDIO_KEY"):
                Setting.put("studio_ai_key", os.environ["DIRECT_STUDIO_KEY"].strip(), secret=True)
            from django.core.cache import cache
            cache.delete("studio_caps")
            self.stdout.write("studio model saved")
        if zernio_key or webhook:
            key = zernio_key or settings.ZERNIO_API_KEY or Setting.get("zernio_key")
            if not key:
                raise CommandError("Zernio key is neither in .env nor in settings")
            try:
                zernio.accounts(key=key)
                prof = zernio.default_profile(key=key)
            except zernio.ZernioError as e:
                raise CommandError(f"invalid Zernio key: {e}")
            if zernio_key:
                Setting.put("zernio_key", zernio_key, secret=True)
            Setting.put("zernio_profile", prof or "")
            if webhook:
                old = Setting.get("zernio_webhook_id")
                if old:
                    try:
                        zernio.delete_webhook(old)
                    except zernio.ZernioError:
                        pass
                wh = zernio.call("POST", "/webhooks", key=key, json={
                    "name": "direct", "url": f"{settings.PUBLIC_URL}/hooks/zernio/",
                    "events": ["account.connected", "account.disconnected", "message.received", "message.sent",
                               "message.failed", "comment.received", "post.published", "post.failed"]})
                wh = wh.get("data", wh)
                Setting.put("zernio_webhook_id", wh["id"])
                Setting.put("zernio_webhook_secret", wh["secret"], secret=True)
                self.stdout.write(f"zernio OK, profile={prof}, webhook={wh['id']} (secret stored encrypted in DB)")
            else:
                self.stdout.write(f"zernio OK, profile={prof}")
        if tg_token:
            from channels_ import telegram
            from channels_.models import Account
            acc = Account(kind="tg")
            try:
                telegram.connect(acc, tg_token.strip())
            except Exception as e:  # noqa: BLE001 - reported to the installer, which keeps going
                raise CommandError(f"telegram: {e}")
            self.stdout.write(f"telegram bot @{acc.username} connected")
        if admin_user:
            if not USERNAME_RE.match(admin_user):
                raise CommandError("invalid username")
            problems = password_problems(admin_password) if admin_password else []
            if problems:
                raise CommandError("weak password: " + ", ".join(problems))
            pw = admin_password or secrets.token_urlsafe(12)
            u, _ = User.objects.get_or_create(username=admin_user)
            u.is_staff = u.is_superuser = True
            u.set_password(pw)
            u.save()
            Setting.objects.get_or_create(key="setup_done", defaults={"value": "1"})
            self.stdout.write(f"admin user={admin_user}" + ("" if os.environ.get("DIRECT_ADMIN_PASSWORD") or kw.get("admin_password") else f" password={pw}"))
