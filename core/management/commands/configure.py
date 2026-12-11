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
        p.add_argument("--tg-token", help="prefer env DIRECT_TG_TOKEN (bot token from @BotFather)")
        p.add_argument("--page-name")
        p.add_argument("--admin-user")
        p.add_argument("--admin-password", help="prefer env DIRECT_ADMIN_PASSWORD; a random one is printed when omitted")

    def handle(self, *a, zernio_key=None, webhook=False, ai_url=None, ai_model=None, ai_key=None, tg_token=None, page_name=None,
               admin_user=None, admin_password=None, **kw):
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
        if page_name:
            Setting.put("page_name", page_name.strip()[:60])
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
