<div align="center">

# Direct Panel &nbsp;·&nbsp; پنل دایرکت

**Self-hosted auto-reply, inbox, scheduling, CRM and analytics for Instagram, WhatsApp and Telegram.**
**پنل خودمیزبان پاسخ خودکار، صندوق پیام، زمان‌بندی، مشتریان و آنالیز برای اینستاگرام، واتس‌اپ و تلگرام.**

[English](#english) &nbsp;|&nbsp; [فارسی](#فارسی)

<img src="docs/screenshots/dashboard-light.webp" width="49%" alt="Dashboard light"> <img src="docs/screenshots/dashboard-dark.webp" width="49%" alt="Dashboard dark">

</div>

---

<a id="english"></a>

# English

## What it is

One panel, one server, your data. Humans-like auto replies (typing delays, rest periods, work hours), a unified inbox, campaign builder with multi-step flows, a **WhatsApp mirror that matches the phone exactly**, scheduling for posts/reels/stories, a built-in browser video editor, a small CRM and Instagram analytics. Persian RTL interface with light and dark themes.

| Area | What you get |
|---|---|
| Campaigns | Post-comment, story and direct campaigns; keywords, buttons, multi-step flows, follow gate, voice messages, timers |
| Inbox | Instagram (direct / story / comment), WhatsApp, Telegram; manual replies pause the bot for that chat |
| WhatsApp | Exact two-way mirror: history, messages typed on the phone, ticks, edits, deletions |
| Scheduling | Posts, carousels, reels, stories and trial reels with cover and exact time |
| Studio | Video editor that runs in your browser (nothing is rendered on the server) |
| Customers | Stages, contact info, tags, notes, follow-up dates, statistics (no invoices on purpose) |
| Analytics | Reach, engagement, health score, best times, optional AI report |
| Safety | Login lockout, forced re-login on browser restart, encrypted stored keys, container hardening |
| Operations | One-line install, in-panel update from GitHub with automatic rollback, one-file backup/restore |

## Requirements

- A Linux server (Ubuntu 22.04/24.04 or Debian 12 recommended), **1 vCPU, 2 GB RAM, 5 GB disk**, root access, ports **80 and 443** free.
- A **domain** pointing to the server (A record). A bare IP also works but gets a self-signed certificate, so Instagram/Telegram webhooks will not reach it.
- Everything else (Docker, Compose, git, rsync …) is installed for you.

## Keys you may be asked for

All are optional at install time and can be added later in **Settings → Connections**.

| Key | Used for | Where to get it |
|---|---|---|
| **Zernio API key** | Instagram messaging, comments, publishing, analytics | https://zernio.com → API keys |
| **AI endpoint + model (+ key)** | Analytics reports and AI replies. Any OpenAI-compatible URL | your provider, e.g. `https://api.openai.com/v1` |
| **Telegram bot token** | Telegram channel | @BotFather |
| **GitHub token** | Updating from a *private* repository only | GitHub → Settings → Fine-grained token, *Contents: Read* |

Instagram goes through Zernio, so **no Meta/Facebook developer app or key is needed**. WhatsApp is linked by scanning a QR code (unofficial, Baileys: there is a ban risk; keep message volume low).

## Install

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --repo https://github.com/babak021/testagram
```

It asks, in English or Persian: domain, time zone, then the optional keys (press Enter to skip). It does **not** ask for an admin: when it finishes it prints a one-time link — open it and create your **super admin** (brand name, username, password, logo) on the first screen.

Non-interactive (automation):

```bash
export DIRECT_ADMIN_PASSWORD='Str0ng#Pass'  DIRECT_ZERNIO_KEY='…'  DIRECT_TG_TOKEN='…'
bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) \
  --repo https://github.com/babak021/testagram --lang en --domain panel.example.com \
  --tz Europe/Berlin --admin-user admin --yes
```

Private repository: the one-liner cannot download a private script anonymously, so pass a read-only token (Contents: Read):

```bash
export GITHUB_TOKEN=github_pat_…
bash <(curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --repo https://github.com/babak021/testagram
```

The token is used for the download and for later updates; it is never written into `.git/config`.
Run `deploy/install.sh --help` for every option (`--http-port`, `--https-port`, `--docker-mirror`, `--no-firewall`, `--no-updater`, `--force`).

What the installer does, in order: checks OS/RAM/disk/network → installs git, rsync, openssl and **Docker** → asks the questions → writes `.env` (random secrets, mode 600) → builds and starts 5 containers (database, web, worker, WhatsApp, Caddy HTTPS) → waits until the panel answers → applies your keys (the super admin is created by you in the browser, on the one-time setup link) → opens the firewall ports in `ufw` (only if it is active) → installs the updater and the `direct-panel` command. Running it again on an installed folder only repairs/starts services; it never overwrites your data or `.env`.

Open `https://your-domain/` and sign in. Then **Settings → Connections**: connect Instagram, scan the WhatsApp QR, add the Telegram bot.

## Everyday commands

```text
direct-panel status                    containers + panel address
direct-panel logs [web|worker|wa|db|caddy]
direct-panel update [--check|--force|--rollback]
direct-panel backup [file]             database + media + WhatsApp session + keys -> one file
direct-panel restore <file>            restore (a safety copy of the current state is made first)
direct-panel uninstall [--purge]       remove the panel (see below)
```

### Update

Panel: **Settings → General → Update** (shows the current version; the server checks GitHub once a day and the button installs only when `VERSION` on GitHub is newer), or `direct-panel update`. The updater downloads the repository, **backs up the database and code**, rebuilds, restarts, checks health, and **rolls back automatically** if anything fails. `.env` and your data are never touched.

To publish a release: raise the number in `VERSION` (e.g. `5.0.0.2`) and push. Commits without a `VERSION` bump are not offered to installs. The updater also pulls fresh base images (`docker compose pull`) before rebuilding. Server AI (WhatsApp/Telegram replies, analytics, studio): `DIRECT_LLM_KEY=… python manage.py configure --llm-url http://host.docker.internal:20128/v1 --llm-model Free` (any OpenAI-compatible gateway; the panel shows no model/key fields, owners only write reply instructions).

### Backup and restore

`direct-panel backup` writes one `.tgz` (default folder `/root/direct-panel-backups`, mode 600). It contains your **secrets and the WhatsApp session**: store it somewhere private. `direct-panel restore FILE` replaces the database, media and WhatsApp session, keeps the file's encryption key so stored API keys stay readable, and re-registers the Zernio webhook. Move to a new server: install, then restore.

Only campaigns (not people/messages)? **Settings → Backup & transfer** exports/imports a JSON file between panels.

### Uninstall

```bash
direct-panel uninstall            # stops and removes containers/images; DATA IS KEPT; reinstall resumes
direct-panel uninstall --purge    # removes everything incl. database, media and the folder; saves a final backup first
```

Docker itself and the folder `/root/direct-panel-backups` are not removed.

## Gallery

<details><summary><b>Dashboard</b></summary>

<img src="docs/screenshots/dashboard-light.webp" width="49%" alt="Dashboard light"> <img src="docs/screenshots/dashboard-dark.webp" width="49%" alt="Dashboard dark">

</details>
<details><summary><b>Campaigns</b></summary>

<img src="docs/screenshots/campaigns-light.webp" width="49%" alt="Campaigns light"> <img src="docs/screenshots/campaigns-dark.webp" width="49%" alt="Campaigns dark">

</details>
<details><summary><b>Instagram inbox</b></summary>

<img src="docs/screenshots/inbox-light.webp" width="49%" alt="Instagram inbox light"> <img src="docs/screenshots/inbox-dark.webp" width="49%" alt="Instagram inbox dark">

</details>
<details><summary><b>WhatsApp mirror</b></summary>

<img src="docs/screenshots/whatsapp-light.webp" width="49%" alt="WhatsApp mirror light"> <img src="docs/screenshots/whatsapp-dark.webp" width="49%" alt="WhatsApp mirror dark">

</details>
<details><summary><b>Customers (small CRM)</b></summary>

<img src="docs/screenshots/customers-light.webp" width="49%" alt="Customers (small CRM) light"> <img src="docs/screenshots/customers-dark.webp" width="49%" alt="Customers (small CRM) dark">

</details>
<details><summary><b>Analytics</b></summary>

<img src="docs/screenshots/analytics-light.webp" width="49%" alt="Analytics light"> <img src="docs/screenshots/analytics-dark.webp" width="49%" alt="Analytics dark">

</details>
<details><summary><b>Update from GitHub</b></summary>

<img src="docs/screenshots/settings-update-light.webp" width="49%" alt="Update from GitHub light"> <img src="docs/screenshots/settings-update-dark.webp" width="49%" alt="Update from GitHub dark">

</details>
<details><summary><b>Campaign backup & transfer</b></summary>

<img src="docs/screenshots/settings-backup-light.webp" width="49%" alt="Campaign backup & transfer light"> <img src="docs/screenshots/settings-backup-dark.webp" width="49%" alt="Campaign backup & transfer dark">

</details>

## Troubleshooting

- **HTTPS error / no certificate**: the domain's A record must point to this server and ports 80/443 must be open; wait a minute and reload.
- **Port already in use**: stop the other web server or use another server; a domain needs 80/443.
- **Cannot reach Docker Hub** (restricted networks): `--docker-mirror https://your-mirror`.
- **Instagram says "needs reconnect"**: Settings → Connections → Reconnect.
- **WhatsApp history is empty**: history is delivered only when a fresh QR link is made; use *Reconnect* once.
- Installer log: `/var/log/direct-panel-install.log`. Service logs: `direct-panel logs`.

## Security notes

- Secrets live only in `.env` (root, mode 600) and encrypted in the database. Back up `.env` (included in `direct-panel backup`).
- The update service runs on the host; the panel container has no Docker/git/root and can only drop a small request file.
- This repository contains no keys, accounts, customer data or server addresses.

## Disclaimer

WhatsApp Web automation is unofficial and may get a number blocked. Use at your own risk and respect each platform's terms.

## License

MIT, see [LICENSE](LICENSE).

---

<a id="فارسی"></a>

<div dir="rtl">

# فارسی

## این برنامه چیست؟

یک پنل روی سرور خودتان، با داده‌های خودتان. پاسخ خودکار شبیه انسان (تأخیر تایپ، استراحت، ساعت کاری)، صندوق پیام یکپارچه، سازندهٔ کمپین با جریان چندمرحله‌ای، **آینهٔ دقیق واتس‌اپ که با گوشی یکی است**، زمان‌بندی پست و ریلز و استوری، ویرایشگر ویدیو داخل مرورگر، یک CRM کوچک و آنالیز اینستاگرام. رابط فارسی راست‌به‌چپ با تم روشن و تیره.

| بخش | امکانات |
|---|---|
| کمپین‌ها | کمپین کامنت پست، استوری و دایرکت؛ کلمه کلیدی، دکمه، جریان چندمرحله‌ای، شرط فالو، پیام صوتی، تایمر |
| صندوق پیام | اینستاگرام (دایرکت / استوری / کامنت)، واتس‌اپ، تلگرام؛ پاسخ دستی ربات همان گفتگو را خاموش می‌کند |
| واتس‌اپ | آینهٔ دوطرفهٔ دقیق: تاریخچه، پیام‌های تایپ‌شده در گوشی، تیک‌ها، ویرایش و حذف |
| زمان‌بندی | پست، کاروسل، ریلز، استوری و ریلز آزمایشی با کاور و زمان دقیق |
| استودیو | ویرایشگر ویدیو که داخل مرورگر شما اجرا می‌شود (روی سرور رندر نمی‌شود) |
| مشتریان | مرحله، اطلاعات تماس، برچسب، یادداشت، تاریخ پیگیری و آمار (عمداً بدون فاکتور) |
| آنالیز | ریچ، تعامل، امتیاز سلامت، بهترین زمان‌ها و گزارش اختیاری با هوش مصنوعی |
| امنیت | قفل ورود، ورود دوباره پس از بستن مرورگر، رمزنگاری کلیدها، کانتینرهای سخت‌شده |
| عملیات | نصب با یک خط، به‌روزرسانی از GitHub با بازگشت خودکار، پشتیبان و بازیابی تک‌فایل |

## پیش‌نیازها

- یک سرور لینوکس (اوبونتو ۲۲.۰۴ یا ۲۴.۰۴ یا دبیان ۱۲ توصیه می‌شود) با **۱ هسته، ۲ گیگابایت رم، ۵ گیگابایت فضا**، دسترسی root و آزاد بودن پورت‌های **۸۰ و ۴۴۳**.
- یک **دامنه** که رکورد A آن به آی‌پی سرور اشاره کند. آی‌پی خالی هم کار می‌کند ولی گواهی خودامضا می‌گیرد و وبهوک اینستاگرام و تلگرام به آن نمی‌رسد.
- بقیه‌چیز (Docker، Compose، git، rsync …) خودکار نصب می‌شود.

## کلیدهایی که ممکن است بخواهد

همه در زمان نصب اختیاری‌اند و بعداً در **تنظیمات ← اتصال‌ها** هم قابل افزودن‌اند.

| کلید | کاربرد | از کجا |
|---|---|---|
| **کلید API زرنیو** | پیام، کامنت، انتشار و آنالیز اینستاگرام | https://zernio.com ← API keys |
| **آدرس و نام مدل هوش مصنوعی (و کلید)** | گزارش آنالیز و پاسخ هوشمند؛ هر آدرس سازگار با OpenAI | سرویس‌دهندهٔ شما، مثلاً `https://api.openai.com/v1` |
| **توکن ربات تلگرام** | کانال تلگرام | @BotFather |
| **توکن GitHub** | فقط برای به‌روزرسانی از مخزن *خصوصی* | GitHub ← Settings ← Fine-grained token با دسترسی *Contents: Read* |

اینستاگرام از طریق زرنیو وصل می‌شود، پس **به اپ یا کلید متا/فیسبوک نیازی نیست**. واتس‌اپ با اسکن QR وصل می‌شود (غیررسمی و بر پایهٔ Baileys؛ احتمال مسدود شدن شماره هست، حجم پیام را کم نگه دارید).

## نصب

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --repo https://github.com/babak021/testagram
```

اسکریپت به فارسی یا انگلیسی می‌پرسد: دامنه و منطقهٔ زمانی، و بعد کلیدهای اختیاری (برای رد کردن Enter بزنید). مدیر را **نمی‌پرسد**: در پایان یک لینک یک‌بارمصرف چاپ می‌کند؛ آن را باز کنید و «سوپرادمین» (نام برند، نام کاربری، رمز، لوگو) را همان‌جا بسازید.

نصب بدون سؤال (برای اتوماسیون):

```bash
export DIRECT_ADMIN_PASSWORD='Str0ng#Pass'  DIRECT_ZERNIO_KEY='…'  DIRECT_TG_TOKEN='…'
bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) \
  --repo https://github.com/babak021/testagram --lang fa --domain panel.example.com \
  --tz Asia/Tehran --admin-user admin --yes
```

مخزن خصوصی: اسکریپت تک‌خطی بدون توکن نمی‌تواند فایل خصوصی را بگیرد؛ توکن فقط‌خواندنی (Contents: Read) بدهید:

```bash
export GITHUB_TOKEN=github_pat_…
bash <(curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --repo https://github.com/babak021/testagram
```

توکن برای دانلود و به‌روزرسانی‌های بعدی استفاده می‌شود و در `.git/config` نوشته نمی‌شود.
همهٔ گزینه‌ها: `deploy/install.sh --help` (`--http-port`، `--https-port`، `--docker-mirror`، `--no-firewall`، `--no-updater`، `--force`).

مراحل نصب‌کننده به ترتیب: بررسی سیستم‌عامل، رم، دیسک و اینترنت ← نصب git و rsync و openssl و **Docker** ← پرسیدن سؤال‌ها ← نوشتن `.env` (کلیدهای تصادفی، دسترسی ۶۰۰) ← ساخت و اجرای ۵ کانتینر (دیتابیس، وب، ورکر، واتس‌اپ، Caddy برای HTTPS) ← صبر تا پنل پاسخ بدهد ← اعمال کلیدها (سوپرادمین را شما در مرورگر و با لینک راه‌اندازی می‌سازید) ← باز کردن پورت‌ها در `ufw` (فقط اگر فعال باشد) ← نصب به‌روزرسانگر و دستور `direct-panel`. اجرای دوباره روی پوشهٔ نصب‌شده فقط سرویس‌ها را ترمیم و اجرا می‌کند و داده یا `.env` را بازنویسی نمی‌کند.

آدرس `https://دامنه-شما/` را باز کنید و وارد شوید. بعد **تنظیمات ← اتصال‌ها**: اینستاگرام را وصل کنید، QR واتس‌اپ را اسکن کنید و ربات تلگرام را اضافه کنید.

## دستورهای روزمره

```text
direct-panel status                    وضعیت کانتینرها و آدرس پنل
direct-panel logs [web|worker|wa|db|caddy]
direct-panel update [--check|--force|--rollback]
direct-panel backup [file]             دیتابیس + رسانه + نشست واتس‌اپ + کلیدها ← یک فایل
direct-panel restore <file>            بازیابی (ابتدا از وضعیت فعلی یک نسخهٔ ایمنی گرفته می‌شود)
direct-panel uninstall [--purge]       حذف پنل (پایین‌تر توضیح داده شده)
```

### به‌روزرسانی

از پنل: **تنظیمات ← عمومی ← به‌روزرسانی** (نسخهٔ فعلی نمایش داده می‌شود؛ سرور روزی یک‌بار GitHub را بررسی می‌کند و دکمه فقط وقتی نصب می‌کند که `VERSION` در GitHub جدیدتر باشد)، یا `direct-panel update`. مخزن دریافت می‌شود، **از دیتابیس و کد پشتیبان گرفته می‌شود**، ساخت و راه‌اندازی مجدد انجام می‌شود، سلامت بررسی می‌شود و اگر چیزی خراب شود **خودکار به نسخهٔ قبل برمی‌گردد**. به `.env` و داده‌ها دست نمی‌زند.

انتشار نسخهٔ جدید: عدد فایل `VERSION` را بالا ببرید (مثلاً `5.0.0.2`) و push کنید؛ کامیت بدون تغییر `VERSION` به نصب‌ها پیشنهاد نمی‌شود. به‌روزرسان قبل از ساخت، ایمیج‌های پایه را هم `docker compose pull` می‌کند. هوش مصنوعی سرور (پاسخ واتس‌اپ/تلگرام، آنالیز، استودیو): `DIRECT_LLM_KEY=… python manage.py configure --llm-url http://host.docker.internal:20128/v1 --llm-model Free`؛ در پنل فیلد مدل و کلید نیست و مالک فقط دستورالعمل پاسخ را می‌نویسد.

### پشتیبان و بازیابی

`direct-panel backup` یک فایل `.tgz` می‌سازد (پوشهٔ پیش‌فرض `/root/direct-panel-backups`، دسترسی ۶۰۰). این فایل **کلیدها و نشست واتس‌اپ** را دارد؛ جای خصوصی نگه دارید. `direct-panel restore FILE` دیتابیس، رسانه و نشست واتس‌اپ را جایگزین می‌کند، کلید رمزنگاری همان فایل را نگه می‌دارد تا کلیدهای ذخیره‌شده خوانا بمانند و وبهوک زرنیو را دوباره ثبت می‌کند. انتقال به سرور جدید: نصب، سپس بازیابی.

فقط کمپین‌ها (نه افراد و پیام‌ها)؟ **تنظیمات ← پشتیبان و انتقال**: خروجی و ورودی JSON بین پنل‌ها.

### حذف

```bash
direct-panel uninstall            # کانتینرها و ایمیج‌ها حذف می‌شود؛ داده‌ها می‌ماند؛ نصب دوباره ادامه می‌دهد
direct-panel uninstall --purge    # همه‌چیز را پاک می‌کند (دیتابیس، رسانه، پوشه)؛ اول یک پشتیبان نهایی می‌گیرد
```

خود Docker و پوشهٔ `/root/direct-panel-backups` حذف نمی‌شوند.

## گالری

<details><summary><b>داشبورد</b></summary>

<img src="docs/screenshots/dashboard-light.webp" width="49%" alt="Dashboard light"> <img src="docs/screenshots/dashboard-dark.webp" width="49%" alt="Dashboard dark">

</details>
<details><summary><b>کمپین‌ها</b></summary>

<img src="docs/screenshots/campaigns-light.webp" width="49%" alt="Campaigns light"> <img src="docs/screenshots/campaigns-dark.webp" width="49%" alt="Campaigns dark">

</details>
<details><summary><b>صندوق پیام اینستاگرام</b></summary>

<img src="docs/screenshots/inbox-light.webp" width="49%" alt="Instagram inbox light"> <img src="docs/screenshots/inbox-dark.webp" width="49%" alt="Instagram inbox dark">

</details>
<details><summary><b>آینهٔ کامل واتس‌اپ</b></summary>

<img src="docs/screenshots/whatsapp-light.webp" width="49%" alt="WhatsApp mirror light"> <img src="docs/screenshots/whatsapp-dark.webp" width="49%" alt="WhatsApp mirror dark">

</details>
<details><summary><b>مشتریان (CRM کوچک)</b></summary>

<img src="docs/screenshots/customers-light.webp" width="49%" alt="Customers (small CRM) light"> <img src="docs/screenshots/customers-dark.webp" width="49%" alt="Customers (small CRM) dark">

</details>
<details><summary><b>آنالیز</b></summary>

<img src="docs/screenshots/analytics-light.webp" width="49%" alt="Analytics light"> <img src="docs/screenshots/analytics-dark.webp" width="49%" alt="Analytics dark">

</details>
<details><summary><b>به‌روزرسانی از GitHub</b></summary>

<img src="docs/screenshots/settings-update-light.webp" width="49%" alt="Update from GitHub light"> <img src="docs/screenshots/settings-update-dark.webp" width="49%" alt="Update from GitHub dark">

</details>
<details><summary><b>پشتیبان و انتقال کمپین‌ها</b></summary>

<img src="docs/screenshots/settings-backup-light.webp" width="49%" alt="Campaign backup & transfer light"> <img src="docs/screenshots/settings-backup-dark.webp" width="49%" alt="Campaign backup & transfer dark">

</details>

## عیب‌یابی

- **خطای HTTPS یا نبود گواهی**: رکورد A دامنه باید به همین سرور اشاره کند و پورت‌های ۸۰ و ۴۴۳ باز باشند؛ یک دقیقه صبر و رفرش.
- **پورت اشغال است**: برنامهٔ وب دیگر را متوقف کنید یا سرور دیگری بگیرید؛ دامنه به ۸۰ و ۴۴۳ نیاز دارد.
- **دسترسی به Docker Hub نیست**: `--docker-mirror https://your-mirror`.
- **اینستاگرام «نیاز به اتصال مجدد» می‌گوید**: تنظیمات ← اتصال‌ها ← اتصال مجدد.
- **تاریخچهٔ واتس‌اپ خالی است**: تاریخچه فقط هنگام اتصال تازهٔ QR می‌آید؛ یک‌بار «اتصال مجدد» بزنید.
- لاگ نصب: `/var/log/direct-panel-install.log` و لاگ سرویس‌ها: `direct-panel logs`.

## نکات امنیتی

- کلیدها فقط در `.env` (root، دسترسی ۶۰۰) و رمزنگاری‌شده در دیتابیس‌اند. از `.env` نسخه بگیرید (در `direct-panel backup` هست).
- سرویس به‌روزرسانی روی هاست اجرا می‌شود؛ کانتینر پنل docker و git و root ندارد و فقط یک فایل درخواست کوچک می‌گذارد.
- این مخزن کلید، حساب، داده مشتری یا آدرس سرور شخصی ندارد.

## سلب مسئولیت

اتوماسیون واتس‌اپ وب غیررسمی است و ممکن است شماره مسدود شود. با مسئولیت خودتان استفاده کنید و قوانین هر پلتفرم را رعایت کنید.

## مجوز

MIT، فایل [LICENSE](LICENSE).

</div>
