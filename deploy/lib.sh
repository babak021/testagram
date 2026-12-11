#!/usr/bin/env bash
# Shared helpers for the installer and the `direct-panel` command: bilingual messages (en/fa), prompts, validators.
# shellcheck disable=SC2034  # variables are used by the scripts that source this file

declare -A T_en T_fa
LANG_UI="${LANG_UI:-en}"
M() { T_en[$1]=$2; T_fa[$1]=$3; }

# ---------------------------------------------------------------- messages
M title        "Direct panel — installer"                                            "پنل دایرکت — نصب‌کنندهٔ خودکار"
M need_root    "Run as root:  sudo bash install.sh"                                  "با کاربر root اجرا کنید:  sudo bash install.sh"
M chk_os       "System: %s, %s CPU, %s MB RAM, %s GB free disk"                       "سیستم: %s، پردازنده %s، رم %s مگابایت، فضای آزاد %s گیگابایت"
M warn_os      "Only Ubuntu and Debian are tested. Continuing anyway."               "فقط اوبونتو و دبیان آزموده شده‌اند. به هر حال ادامه می‌دهم."
M bad_arch     "Unsupported CPU architecture: %s (need x86_64 or aarch64)."          "معماری پردازنده پشتیبانی نمی‌شود: %s (x86_64 یا aarch64 لازم است)."
M low_ram      "Only %s MB RAM; 2048 MB is recommended. The panel may be slow."       "فقط %s مگابایت رم دارید؛ ۲۰۴۸ توصیه می‌شود. ممکن است پنل کند باشد."
M low_disk     "Only %s GB free disk; at least 5 GB is needed."                       "فقط %s گیگابایت فضای آزاد دارید؛ حداقل ۵ لازم است."
M no_net       "Cannot reach %s. Check the server's internet access and DNS."         "به %s دسترسی نیست. اینترنت و DNS سرور را بررسی کنید."
M port_busy    "Port %s is already used by another program. Stop it, or pick other ports with --http-port / --https-port."  "پورت %s را برنامهٔ دیگری گرفته است. آن را متوقف کنید یا با --http-port و --https-port پورت دیگری بدهید."
M pkgs         "Installing required packages (git, curl, rsync, openssl)…"            "نصب بستهٔ مورد نیاز (git، curl، rsync، openssl)…"
M docker_inst  "Installing Docker (a few minutes)…"                                   "نصب Docker (چند دقیقه)…"
M docker_ok    "Docker %s is ready."                                                  "Docker نسخهٔ %s آماده است."
M docker_fail  "Docker could not be installed. Install it by hand (https://docs.docker.com/engine/install/) and run this again. If the server cannot reach Docker, use --docker-mirror URL."  "نصب Docker انجام نشد. آن را دستی نصب کنید (https://docs.docker.com/engine/install/) و دوباره اجرا کنید. اگر سرور به Docker دسترسی ندارد از --docker-mirror آدرس استفاده کنید."
M mirror_set   "Docker registry mirror set: %s"                                       "آینهٔ رجیستری Docker تنظیم شد: %s"
M existing     "An installation already exists in %s. Its settings and data are kept; I only repair and start the services."  "در %s قبلاً نصب شده است. تنظیمات و داده‌ها حفظ می‌شود؛ فقط سرویس‌ها را ترمیم و راه‌اندازی می‌کنم."
M fetching     "Downloading the panel from %s …"                                      "دریافت پنل از %s …"
M intro        "A few questions. Press Enter to accept the value in [brackets]; optional items can be skipped."  "چند سؤال می‌پرسم. با Enter مقدار داخل [ ] پذیرفته می‌شود؛ مواردِ اختیاری را می‌توانید رد کنید."
M q_domain     "Panel address: a domain (panel.example.com) or this server's IP"      "آدرس پنل: دامنه (panel.example.com) یا آی‌پی همین سرور"
M h_domain     "A domain gets a free trusted HTTPS certificate (required for Instagram and Telegram). An IP uses a self-signed certificate."  "دامنه گواهی HTTPS معتبر و رایگان می‌گیرد (برای اینستاگرام و تلگرام لازم است). آی‌پی گواهی خودامضا دارد."
M q_tz         "Time zone"                                                            "منطقهٔ زمانی"
M q_page       "Page / brand name shown in the panel"                                 "نام پیج یا برند که در پنل نمایش داده می‌شود"
M q_admin      "Admin username (letters/digits, 3-32)"                                "نام کاربری مدیر (حرف و عدد، ۳ تا ۳۲ کاراکتر)"
M q_pass       "Admin password"                                                       "رمز عبور مدیر"
M q_pass2      "Repeat the password"                                                  "رمز را دوباره بنویسید"
M q_zernio     "Zernio API key for Instagram (Enter to skip)"                         "کلید API زرنیو برای اینستاگرام (Enter = رد کردن)"
M h_zernio     "Instagram works through Zernio (https://zernio.com → API keys). No Meta/Facebook key is needed."  "اینستاگرام از طریق زرنیو کار می‌کند (https://zernio.com ← API keys). کلید متا/فیسبوک لازم نیست."
M q_ai_url     "AI endpoint base URL, OpenAI-compatible (Enter to skip)"             "آدرس مدل هوش مصنوعی، سازگار با OpenAI (Enter = رد کردن)"
M h_ai         "Optional. Used for analytics reports and AI replies. Example: https://api.openai.com/v1"  "اختیاری. برای گزارش آنالیز و پاسخ هوشمند. مثال: https://api.openai.com/v1"
M q_ai_model   "AI model name"                                                        "نام مدل"
M q_ai_key     "AI API key (Enter if none)"                                           "کلید API مدل (اگر ندارد Enter)"
M q_tg         "Telegram bot token from @BotFather (Enter to skip)"                   "توکن ربات تلگرام از @BotFather (Enter = رد کردن)"
M q_ghtoken    "GitHub token for updates from a private repository (Enter to skip)"   "توکن GitHub برای به‌روزرسانی از مخزن خصوصی (Enter = رد کردن)"
M e_domain     "Enter a valid domain name or IPv4 address."                           "دامنهٔ معتبر یا آی‌پی ۴ وارد کنید."
M e_port       "Enter a port number between 1 and 65535."                             "عددی بین ۱ تا ۶۵۵۳۵ وارد کنید."
M e_tz         "Unknown time zone. Example: Asia/Tehran, Europe/Berlin."              "منطقهٔ زمانی ناشناخته است. مثال: Asia/Tehran"
M e_user       "Username: start with a letter, then letters, digits, . _ -  (3-32 characters)."  "نام کاربری با حرف شروع شود و فقط حرف، عدد و . _ - داشته باشد (۳ تا ۳۲ کاراکتر)."
M e_pass       "Password must have: %s"                                               "رمز باید این‌ها را داشته باشد: %s"
M e_mismatch   "The two passwords differ."                                            "دو رمز یکسان نیستند."
M e_url        "Enter a full http(s) URL."                                            "آدرس کامل http(s) وارد کنید."
M e_key        "That does not look like a key (no spaces, at least 10 characters)."  "این شبیه کلید نیست (بدون فاصله، حداقل ۱۰ کاراکتر)."
M pw_rules     "8+ characters, ASCII only, upper + lower case, a digit and a symbol"  "حداقل ۸ کاراکتر انگلیسی، حرف بزرگ و کوچک، عدد و نماد"
M dns_warn     "%s points to %s but this server is %s. HTTPS will not work until the DNS record is fixed."  "%s به %s اشاره می‌کند ولی آی‌پی این سرور %s است. تا اصلاح DNS، HTTPS کار نمی‌کند."
M dns_none     "%s does not resolve yet. Create an A record to this server's IP, otherwise HTTPS cannot be issued."  "%s هنوز resolve نمی‌شود. یک رکورد A به آی‌پی این سرور بسازید وگرنه گواهی HTTPS صادر نمی‌شود."
M domain_ports "A domain needs port 80 for its certificate check. Using 80 for HTTP (HTTPS can stay on your port)."  "دامنه برای صدور گواهی به پورت ۸۰ نیاز دارد. پورت HTTP روی ۸۰ می‌ماند (HTTPS روی پورت دلخواه شما می‌تواند باشد)."
M env_write    "Writing the configuration (/.env, permissions 600)…"                  "نوشتن تنظیمات (.env با دسترسی ۶۰۰)…"
M building     "Building and starting the panel — the first run takes 5-10 minutes…"  "ساخت و راه‌اندازی پنل — بار اول ۵ تا ۱۰ دقیقه طول می‌کشد…"
M waiting      "Waiting for the panel to answer…"                                     "منتظر پاسخ پنل…"
M build_fail  "The build or start failed. The reason is in the lines above (usually: no internet/DNS to PyPI, Docker Hub or npm, or a full disk). Fix it and run the installer again; nothing was lost."  "ساخت یا راه‌اندازی ناموفق بود. دلیلش در خط‌های بالاست (معمولاً قطع اینترنت/DNS به PyPI یا Docker Hub یا npm، یا پر بودن دیسک). رفعش کنید و نصب‌کننده را دوباره اجرا کنید؛ چیزی از دست نرفته."
M resuming     "A previous installation was interrupted. Continuing it with the same secrets and address."  "نصب قبلی نیمه‌کاره مانده بود. با همان کلیدها و آدرس ادامه می‌دهم."
M unhealthy    "The panel did not become healthy. Last log lines:"                    "پنل سالم بالا نیامد. آخرین خط‌های لاگ:"
M healthy      "The panel is running."                                                "پنل در حال اجراست."
M adm_made     "Admin account created."                                               "حساب مدیر ساخته شد."
M adm_skip     "Admin not created here; use the one-time setup link below."           "مدیر اینجا ساخته نشد؛ از لینک راه‌اندازی یک‌بارمصرف زیر استفاده کنید."
M zer_ok       "Zernio key accepted and the webhook is registered."                   "کلید زرنیو پذیرفته شد و وبهوک ثبت شد."
M zer_fail     "Zernio setup failed (%s). Add the key later: Settings → Connections."  "تنظیم زرنیو انجام نشد (%s). بعداً در تنظیمات ← اتصال‌ها وارد کنید."
M ai_ok        "AI endpoint saved."                                                   "مدل هوش مصنوعی ذخیره شد."
M tg_ok        "Telegram bot connected."                                              "ربات تلگرام وصل شد."
M tg_fail      "Telegram was not connected (%s). Do it later: Settings → Connections."  "تلگرام وصل نشد (%s). بعداً در تنظیمات ← اتصال‌ها انجام دهید."
M upd_ok       "In-panel updater installed (Settings → Update)."                      "به‌روزرسانگر داخل پنل نصب شد (تنظیمات ← به‌روزرسانی)."
M upd_skip     "Updater not configured (%s)."                                         "به‌روزرسانگر تنظیم نشد (%s)."
M fw_open      "Firewall: opened ports %s."                                           "فایروال: پورت‌های %s باز شد."
M fw_skip      "Firewall (ufw) is not active; nothing changed. Make sure ports %s are reachable."  "فایروال (ufw) فعال نیست؛ چیزی تغییر نکرد. مطمئن شوید پورت‌های %s در دسترس‌اند."
M cli_ok       "Command installed: direct-panel"                                      "دستور نصب شد: direct-panel"
M cli_other    "The command direct-panel already belongs to another installation (%s). Use %s/deploy/panel.sh for this one."  "دستور direct-panel مال نصب دیگری است (%s). برای این نصب از %s/deploy/panel.sh استفاده کنید."
M finished     "Installation finished"                                                "نصب کامل شد"
M d_open       "Open the panel"                                                       "آدرس پنل"
M d_admin      "Admin user"                                                           "کاربر مدیر"
M d_setup      "Open this link now and create your SUPER ADMIN (first screen, valid once)"  "همین لینک را باز کنید و «سوپرادمین» را بسازید (اولین صفحه، یک‌بار مصرف)"
M d_secrets    "Secrets are stored only in %s/.env (root, mode 600). Back it up somewhere safe."  "کلیدها فقط در %s/.env هستند (root، دسترسی ۶۰۰). از آن جایی امن نسخه بگیرید."
M d_next       "Next steps:  Settings → Connections: connect Instagram (Zernio), scan the WhatsApp QR, add the Telegram bot."  "گام بعد: تنظیمات ← اتصال‌ها: اینستاگرام (زرنیو) را وصل کنید، QR واتس‌اپ را اسکن کنید، ربات تلگرام را اضافه کنید."
M d_cmds       "Useful commands"                                                      "دستورهای کاربردی"
M c_status     "status      show containers and the panel address"                    "status      وضعیت سرویس‌ها و آدرس پنل"
M c_health     "health      read-only health report (containers, channels, queue, errors)"        "health      گزارش سلامت فقط‌خواندنی (سرویس‌ها، کانال‌ها، صف، خطاها)"
M c_logs       "logs [svc]  follow the logs (web, worker, wa, db, caddy)"              "logs [svc]  مشاهدهٔ زندهٔ لاگ (web، worker، wa، db، caddy)"
M c_update     "update      update from GitHub (backup + health check + auto rollback)"  "update      به‌روزرسانی از GitHub (پشتیبان + بررسی سلامت + بازگشت خودکار)"
M c_backup     "backup      save database, media, WhatsApp session and keys to one file"  "backup      ذخیرهٔ دیتابیس، رسانه، نشست واتس‌اپ و کلیدها در یک فایل"
M c_restore    "restore F   restore from a backup file"                               "restore F   بازیابی از فایل پشتیبان"
M c_uninstall  "uninstall   remove the panel from this server"                        "uninstall   حذف کامل پنل از این سرور"
M ua_log       "Log of this installation: %s"                                         "لاگ این نصب: %s"
M dns_ipmode   "An IP address has no trusted HTTPS certificate, so Instagram/Zernio webhooks and Telegram cannot reach the panel. Use a domain for those."  "آی‌پی گواهی HTTPS معتبر ندارد؛ پس وبهوک اینستاگرام/زرنیو و تلگرام به پنل نمی‌رسد. برای آن‌ها دامنه بگیرید."
M cfg_fail     "Could not save this setting (%s). Add it later in the panel settings."  "این تنظیم ذخیره نشد (%s). بعداً در تنظیمات پنل وارد کنید."
M adm_fail     "Admin account was not created (%s). Use the one-time setup link below."  "حساب مدیر ساخته نشد (%s). از لینک راه‌اندازی یک‌بارمصرف زیر استفاده کنید."
# --- direct-panel command
M no_install   "No installation found. Install first: see README."                    "نصبی پیدا نشد. اول نصب کنید (راهنمای README)."
M st_url       "Panel address"                                                        "آدرس پنل"
M st_admin     "Admin path (Django admin)"                                            "مسیر ادمین جنگو"
M st_ver       "Installed version"                                                    "نسخهٔ نصب‌شده"
M bk_run       "Creating the backup…"                                                 "ساخت پشتیبان…"
M bk_done      "Backup saved: %s  (%s). It contains secrets and the WhatsApp session — keep it private."  "پشتیبان ذخیره شد: %s  (%s). شامل کلیدها و نشست واتس‌اپ است؛ آن را خصوصی نگه دارید."
M bk_fail      "Backup failed: %s"                                                    "پشتیبان‌گیری ناموفق بود: %s"
M rs_need      "Usage: direct-panel restore <backup-file>"                            "استفاده: direct-panel restore <فایل-پشتیبان>"
M rs_warn      "This REPLACES the current database, media and WhatsApp session with the backup."  "این کار دیتابیس، رسانه و نشست واتس‌اپ فعلی را با پشتیبان جایگزین می‌کند."
M rs_done      "Restore finished. The Zernio webhook was re-registered for this address. If the address changed, reconnect the Telegram bot (Settings → Connections); the WhatsApp session was restored."  "بازیابی کامل شد. وبهوک زرنیو برای این آدرس دوباره ثبت شد. اگر آدرس عوض شده، ربات تلگرام را دوباره وصل کنید (تنظیمات ← اتصال‌ها)؛ نشست واتس‌اپ بازیابی شده است."
M rs_bad       "That file is not a valid backup: %s"                                  "این فایل پشتیبان معتبری نیست: %s"
M confirm_yes  "Type YES to continue"                                                 "برای ادامه YES را تایپ کنید"
M cancelled    "Cancelled. Nothing was changed."                                      "لغو شد. چیزی تغییر نکرد."
M un_intro     "This removes the panel from this server:"                             "این کار پنل را از این سرور حذف می‌کند:"
M un_l1        "containers, networks and images of the panel (Docker itself stays installed)"   "کانتینرها و ایمیج‌های پنل (خود Docker حذف نمی‌شود)"
M un_l2        "the in-panel updater (systemd) and the direct-panel command"           "به‌روزرسانگر داخل پنل (systemd) و دستور direct-panel"
M un_l3        "firewall rules the installer opened"                                   "قاعده‌های فایروالی که نصب‌کننده باز کرده بود"
M un_l4        "ALL DATA: database, uploaded media, WhatsApp session, and the folder %s"  "همهٔ داده‌ها: دیتابیس، رسانه‌ها، نشست واتس‌اپ و پوشهٔ %s"
M un_keep      "Data is KEPT (database, media, WhatsApp session and %s). Reinstall later to resume."  "داده‌ها حفظ می‌شود (دیتابیس، رسانه، نشست واتس‌اپ و %s). بعداً با نصب دوباره ادامه می‌دهید."
M un_backup    "A final backup is saved first: %s"                                    "ابتدا یک پشتیبان نهایی ذخیره می‌شود: %s"
M un_type      "Type DELETE to confirm"                                               "برای تأیید DELETE را تایپ کنید"
M un_done      "The panel was removed from this server."                              "پنل از این سرور حذف شد."
M un_kept      "Containers stopped and removed; data kept in %s and Docker volumes."  "کانتینرها متوقف و حذف شدند؛ داده در %s و volumeهای Docker مانده است."
M need_arg     "Unknown command: %s"                                                  "دستور ناشناخته: %s"
M usage        "Usage: direct-panel <command>"                                        "استفاده: direct-panel <دستور>"

# ---------------------------------------------------------------- output
if [ -t 1 ]; then C_R=$'\e[31m'; C_G=$'\e[32m'; C_Y=$'\e[33m'; C_B=$'\e[1m'; C_D=$'\e[2m'; C_0=$'\e[0m'; else C_R=; C_G=; C_Y=; C_B=; C_D=; C_0=; fi
t() { local k=$1 f; shift; if [ "$LANG_UI" = fa ]; then f=${T_fa[$k]:-${T_en[$k]:-$k}}; else f=${T_en[$k]:-$k}; fi; # shellcheck disable=SC2059
  printf "$f" "$@"; }
say()  { printf '%s\n' "$(t "$@")"; }
step() { printf '\n%s▶ %s%s\n' "$C_B" "$(t "$@")" "$C_0"; }
ok()   { printf '%s✔%s %s\n' "$C_G" "$C_0" "$(t "$@")"; }
warn() { printf '%s! %s%s\n' "$C_Y" "$(t "$@")" "$C_0" >&2; }
die()  { printf '%s✘ %s%s\n' "$C_R" "$(t "$@")" "$C_0" >&2; exit 1; }
dim()  { printf '%s%s%s\n' "$C_D" "$(t "$@")" "$C_0"; }

# ---------------------------------------------------------------- input
INTERACTIVE=1
tty_ok() { [ -r /dev/tty ] && : </dev/tty 2>/dev/null; }

# ask VAR KEY [default] [secret 0/1] [validator]   — a value already in VAR (flag/env) is kept and not asked again
ask() {
  local var=$1 key=$2 def=${3-} secret=${4:-0} val=${5:-} line
  [ -n "${!var-}" ] && return 0
  if [ "$INTERACTIVE" != 1 ]; then printf -v "$var" '%s' "$def"; return 0; fi
  while :; do
    local pr; pr="$(t "$key")${def:+ [$def]}: "
    if [ "$secret" = 1 ]; then read -r -s -p "$pr" line </dev/tty; printf '\n' >/dev/tty
    else read -r -p "$pr" line </dev/tty; fi
    line=${line:-$def}
    if [ -z "$val" ] || "$val" "$line"; then printf -v "$var" '%s' "$line"; return 0; fi
  done
}

# ---------------------------------------------------------------- validators (print the reason, return 1)
v_opt()    { [ -z "$1" ] && return 0; "$2" "$1"; }
v_domain() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] && return 0
             [[ $1 =~ ^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}$ ]] && return 0
             [ "$1" = localhost ] && return 0; warn e_domain; return 1; }
v_port()   { [[ $1 =~ ^[0-9]+$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ] && return 0; warn e_port; return 1; }
v_tz()     { [ -f "/usr/share/zoneinfo/$1" ] && return 0; warn e_tz; return 1; }
v_user()   { [[ $1 =~ ^[A-Za-z][A-Za-z0-9_.-]{2,31}$ ]] && return 0; warn e_user; return 1; }
v_name()   { [ -n "$1" ] && [ "${#1}" -le 60 ] && return 0; return 1; }
v_url()    { [[ $1 =~ ^https?://[^[:space:]]+$ ]] && return 0; warn e_url; return 1; }
v_key()    { [[ $1 =~ ^[^[:space:]]{10,300}$ ]] && return 0; warn e_key; return 1; }
v_tgtoken(){ [[ $1 =~ ^[0-9]{5,}:[A-Za-z0-9_-]{20,}$ ]] && return 0; warn e_key; return 1; }
pw_problems() {
  local p=$1 out=() LC_ALL=C
  [ "${#p}" -ge 8 ] || out+=("8+")
  [[ $p =~ ^[\!-\~]+$ ]] || out+=("ASCII")
  [[ $p =~ [A-Z] ]] || out+=("A-Z"); [[ $p =~ [a-z] ]] || out+=("a-z"); [[ $p =~ [0-9] ]] || out+=("0-9")
  [[ $p =~ [^A-Za-z0-9] ]] || out+=("!@#")
  [ "${#out[@]}" -eq 0 ] || { local IFS=' '; echo "${out[*]}"; return 1; }
}
v_pass() { local r; if r=$(pw_problems "$1"); then return 0; fi; warn e_pass "$(t pw_rules)"; return 1; }

rand_hex() { openssl rand -hex "$1"; }
public_ip() { curl -4fsS --max-time 6 https://api.ipify.org 2>/dev/null || curl -4fsS --max-time 6 https://ifconfig.me 2>/dev/null || true; }
