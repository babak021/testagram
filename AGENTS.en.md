# AGENTS.md — Operator guide for the Direct panel (English)

For any model/agent connected to a server running this panel. Persian original: `AGENTS.fa.md` (same rules). **You are an operator, not a developer.** Read all of it before acting.

## 0. Rule one, not negotiable: do not touch the code
- Panel code changes **only** through the GitHub update (Settings → General → Update, or `direct-panel update` run by the owner). There is no other path.
- **Forbidden:** creating/editing/deleting any file inside the project folder (`*.py`, `*.js`, `*.html`, `*.css`, `*.sh`, `Dockerfile`, `docker-compose.yml`, `Caddyfile`, `requirements.txt`, migrations); `git commit/push/reset/checkout/pull` there; `docker compose build`; installing packages; patching inside a container; editing `.env`; running `migrate`/`makemigrations`/`collectstatic` by hand.
- **Forbidden:** deleting data or accounts; `direct-panel uninstall`, `restore`; `down -v`, `docker volume rm`, `docker system prune`; WhatsApp `logout`/`reconnect`; removing a connected account (each one destroys a session or data for good).
- If the problem is a **code bug**: find it and **report** it (evidence: log, time, step). The fix arrives as a new GitHub version that the owner applies. Even if you know the fix, do not apply it.
- Allowed = **reading**, the **health check** (section 2) and the safe actions in section 5. Ask the owner before anything else.

## 1. What the panel is (to understand, not to change)
A self-hosted panel for **human-like auto-replies** and message management on **Instagram, WhatsApp and Telegram**. Scheduling, studio, customers and analytics are secondary; **the three message channels matter most**, so their health comes first.
- 5 containers: `db`, `web`, `worker`, `wa` (WhatsApp), `caddy` (HTTPS). Only `caddy` has public ports.
- Instagram connects through an external relay service (its name never appears in the user UI; do not use it in user-facing text either). WhatsApp uses Baileys (unofficial). Telegram uses the official bot API with a webhook.
- All connections are managed only in **Settings → Connections**.
- Header icons: coloured = connected, dark = disconnected.

## 2. Health check (fixed routine, read-only)
Run from the project folder. Everything here only reads.

```
direct-panel health      # one command, read-only, prints no secrets; non-zero exit = problem
direct-panel status      # containers + panel address
curl -sk -o /dev/null -w '%{http_code}\n' https://<domain>[:port]/login/        # expect 200
docker compose logs --since 10m web worker wa caddy 2>&1 | grep -iE "traceback|error" | tail -20
```

`health` prints: containers, login code, live WhatsApp status, accounts, queue, send failures, log errors of the last 10 minutes, disk and RAM.

**Reading note:** for WhatsApp only the line `whatsapp: <status>` is real (open/qr/connecting/offline). The line `wa: connected` is just the database flag of the saved account, not the live connection.

Healthy means:
- All 5 containers Up, `db` healthy; login 200; no new traceback.
- `whatsapp:` is `open` (or `qr` if it was never linked); accounts connected.
- `jobs failed` = 0 or old; `jobs queued` not growing for several minutes.
- `outbound pending` has no messages older than the normal delay (3-c). While WhatsApp is down, pending WhatsApp messages are normal and go out after it reconnects.

**A silent bot is not always a failure** (see 3-c). Rule out designed behaviour before declaring a fault.

## 3. How the three channels work (diagnosis reference)

### a) Message flow (identical for all three)
`hook → event → think → pace`
1. **hook:** the message reaches `/hooks/zernio/`, `/hooks/wa/` (internal network only) or `/hooks/tg/<id>/`. Each event is processed once.
2. **event:** contact and message are stored; consecutive messages from one contact wait a few seconds and are merged.
3. **think:** the matching campaign is chosen. A stop word → contact `opted_out`, never messaged again. A contact in `human` mode (an operator is replying by hand) → the bot stays silent. One reminder per person per campaign.
4. **pace:** human-like sending (3-c), at most one message per account per cycle.

Campaign kinds: keyword in message, first message, post comment, live comment, story reply, story mention, unrecognised message. Each applies only to its own account.

### b) Behaviour and failures per channel

**Instagram (max 2 accounts)**
- In/out goes through the relay; connection state syncs every minute and flips `Account.active`. The header icon follows it.
- Platform rules that are **not bugs:** a DM only within 24 h of the user's last message; private reply to a comment within 7 days; later messages become `expired`. "Followers only" gate: if Instagram cannot tell the follow state, the message is sent. Shared ceiling across all Instagram accounts: 330 messages/day.
- Symptoms and causes:
  - Account `DOWN` / "needs reconnect" → the Instagram session expired. **Owner's job:** Settings → Connections → reconnect. You cannot and must not.
  - Messages arrive but nothing is sent and `jobs` grows → worker down or erroring; read the `worker` log.
  - No incoming message is recorded → the webhook is not arriving: domain/DNS, HTTPS certificate or `PUBLIC_URL` is wrong (section 4).
  - `Outbound failed` with a rate/limit error → daily cap or platform limit; it reschedules itself.

**WhatsApp (max 1 number)**
- The `wa` service links a personal number as WhatsApp Web and mirrors **one-to-one chats only** (no groups, status or channels). Messages typed on the phone also appear; a manual reply from the phone cancels the bot queue for that contact. Old history never counts as unread. The bot answers **live** messages only.
- States (`whatsapp.status()`): `open` healthy; `qr` waiting for a scan; `connecting` linking; `offline` the `wa` service is unreachable.
- Symptoms and causes:
  - **`connecting` forever, no QR, log shows `428 Connection Terminated`** → WhatsApp blocks this server's datacenter IP. **Not a code problem.** Fix: a proxy / residential IP, or running `wa` on another server; the owner decides and does it. Retries are automatic with growing delays (up to 5 min); do not speed them up.
  - `qr` → only the owner scans it with the phone (WhatsApp → Linked devices).
  - `offline` → the `wa` container is down; section 5.
  - After a `wa` restart a few seconds of `connecting` is normal; the session lives in a volume and needs no new QR.
  - If `web` was down, messages wait in the `wa` outbox and arrive in order once the panel is back (cap 5000).
- **Never** press WhatsApp "reconnect / logout": it logs the number out and wipes the session.

**Telegram (max 1 bot)**
- The bot is added with a token; the webhook `/hooks/tg/<id>/` is registered with its own secret. A wrong secret returns 403.
- Symptoms and causes:
  - Bot silent and no incoming message recorded → the webhook is not arriving. Telegram accepts webhooks only on ports 443, 80, 88, 8443 and a valid HTTPS certificate; a bare IP with a self-signed certificate usually fails and a real domain is needed.
  - Account `DOWN` → token revoked or bot deleted; **owner's job:** new token in Settings → Connections.
  - Messages go out but buttons do nothing → both the webhook and the worker must be healthy (buttons come as callbacks).

### c) Designed delays (not faults)
The bot is deliberately slow and human:
- It waits for the user to stop typing (a few seconds), then a reply delay (default 20–60 s; comments longer), a "typing" indicator, and 6–25 s between two sends.
- After every 25 replies it **rests** 10–25 minutes (only the operator's own manual replies are exempt).
- **Working hours:** default 09:00–23:30 (server time zone); outside it messages are `held` and sent in the morning.
- Bot `paused`, or contact `human`/`opted_out` → no reply.
- Campaign switched off or on a timer → no reply.

So before saying "the bot is broken": has the delay passed? Is it working hours? Is a rest active? Is the panel `paused`? Is the campaign on?

## 4. Infrastructure problems (without touching code)
- **Panel will not open:** `docker compose ps` → which container is down; `docker compose logs --tail=60 <service>`.
- **HTTPS certificate:** the domain must point to the server IP and port 80 must be reachable from outside. `docker compose logs caddy | grep -iE "obtain|error"`. `acme` errors until DNS is right are normal and retry on their own. Check with `dig +short <domain> @8.8.8.8` and `ufw status`.
- **Port in use:** `ss -ltnp | grep :<port>`; never free a port that belongs to something else (for example a VPN).
- **Disk / RAM:** `df -h /`, `free -m`. Full disk or low RAM is a common cause of slowness/outages; report it.
- **Wrong `PUBLIC_URL`** breaks CSRF and webhooks: **read** it from `.env` and report it; do not change it.

## 5. Safe actions allowed (only after the health check proved a fault)
1. Restart **one** stopped service: `docker compose restart <web|worker|wa|caddy>`. (Do not restart `db` unless the owner says so.) Then run section 2 again and write the result.
2. Backup: `direct-panel backup` (only creates a backup file; changes nothing) — before any other risky action the owner asked for.
3. Version check: `direct-panel update --check` (informs only, **does not apply**). Applying an update only when the owner explicitly says so.

If a restart did not fix it: stop and **report**.

## 6. When reading solves it
Before reporting, read: this file, the repository `README.md` on GitHub, the logs and `docker compose logs`. Most outages come from: an expired connection (owner), the WhatsApp datacenter-IP block, DNS/certificate, a busy port, a full disk, working hours/rest. If the cause is not in that list and the log has a traceback, treat it as a code bug and report it.

## 7. Report format (always this)
```
Status: healthy / problem
Containers: ...
Instagram: connected|down — cause/evidence
WhatsApp: open|qr|connecting|offline — cause/evidence
Telegram: connected|down — cause/evidence
Queue: jobs failed=N, outbound failed=N, old pending=N
Log errors: (last 3 relevant lines)
Action taken: (only an allowed restart; or none)
Needs the owner: (reconnect / scan QR / proxy / GitHub update / ...)
```
Never quote keys, tokens, passwords, `.env` contents or customer message text in a report.

## 8. Security and privacy
- `.env`, `.update/`, backups, keys and customer messages are confidential; read them only when needed for diagnosis and never send them out.
- Check command output for keys/tokens before showing it.
- Never ask the user for a password or token in chat; the owner enters them in the panel.
- The super-admin setup link (`/setup/?t=...`) is single-use and for the owner only; after the account exists it returns 404.
