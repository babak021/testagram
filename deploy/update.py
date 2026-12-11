#!/usr/bin/env python3
"""Host-side updater for the panel (runs as root, started by systemd when a request file appears in .update/inbox/).

The containers are hardened (no docker, no git, no root), so the panel only writes a small JSON request; this script
re-validates it, pulls the code from GitHub, backs up, rebuilds, restarts, checks health and rolls back on failure.
Progress is written to .update/state.json, which the panel reads.   Usage:  update.py run | update.py check
"""
import base64
import datetime as dt
import fcntl
import gzip
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

ROOT = os.path.realpath(os.environ.get("DIRECT_ROOT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PRIV = os.path.join(ROOT, ".update")                 # root only: token, source checkout, backups
IPC = os.path.join(PRIV, "ipc")                      # the ONLY part the panel container sees: inbox/ + state.json
INBOX, STATE = os.path.join(IPC, "inbox"), os.path.join(IPC, "state.json")
WORK, BACK, CFG, LOCK = (os.path.join(PRIV, x) for x in ("work", "backups", "cfg.json", "lock"))
SRC = os.path.join(WORK, "src")
NO_DOCKER = os.environ.get("DIRECT_UPDATE_NO_DOCKER") == "1"          # tests only
GITHUB = r"https://github\.com/[A-Za-z0-9._-]{1,39}/[A-Za-z0-9._-]{1,100}"
REPO_RE = re.compile(GITHUB + (r"|file:///[A-Za-z0-9_./-]{1,200}" if os.environ.get("DIRECT_UPDATE_ALLOW_LOCAL") == "1" else ""))
BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,59}")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{10,255}")
EXCLUDES = ["/.git", "/.update", "/.env", "/.install-meta", "/wa/node_modules", "/frontend/node_modules", "/design", "/.hermes", "__pycache__", "*.pyc", "/.hermes", "/.coverage", "/.ruff_cache", "/.venv", "/docker-compose.override.yml"]
NEED = ["manage.py", "docker-compose.yml", "Dockerfile", "requirements.txt", "deploy/update.py", "direct/settings.py"]
KEEP_BACKUPS = 5
S = {}
TOKEN = ""


def version(base):
    """VERSION file -> (text, tuple). Missing/garbled -> ("", ())."""
    try:
        with open(os.path.join(base, "VERSION")) as f:
            v = f.read(40).strip()
    except OSError:
        return "", ()
    return (v, tuple(int(x) for x in v.split("."))) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,4}", v) else ("", ())


def newer(remote_sha, installed_sha):
    """A release is a VERSION bump on GitHub; a plain commit without a bump is not offered. No VERSION file -> compare commits."""
    rv, iv = version(SRC)[1], version(ROOT)[1]
    return rv > iv if rv and iv else remote_sha != installed_sha


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _atomic(path, obj, mode):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".w")
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def save(**kw):
    S.update(kw, updated=now())
    _atomic(STATE, S, 0o644)


def cfg():
    try:
        with open(CFG) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def put_cfg(**kw):
    c = cfg(); c.update(kw)
    _atomic(CFG, c, 0o600)
    return c


def clean(s):
    s = str(s)
    return s.replace(TOKEN, "***") if TOKEN else s


def log(msg):
    S.setdefault("log", []).append(f"{dt.datetime.now().strftime('%H:%M:%S')}  {clean(msg)}"[:300])
    S["log"] = S["log"][-80:]
    save()


def sh(cmd, check=True, timeout=1800, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=kw.pop("cwd", ROOT), **kw)
    out = clean((r.stdout or "") + (r.stderr or "")).strip()
    if out:
        for line in out.splitlines()[-6:]:
            log("  " + line)
    if check and r.returncode:
        raise RuntimeError(f"{os.path.basename(cmd[0])} {cmd[1] if len(cmd) > 1 else ''} failed ({r.returncode})")
    return r


def git(args, auth=True, **kw):
    pre = ["-c", "core.hooksPath=/dev/null", "-c", "protocol.version=2"]
    if auth and TOKEN:
        pre += ["-c", "http.extraHeader=Authorization: Basic " + base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()]
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": WORK, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    if os.environ.get("DIRECT_UPDATE_ALLOW_LOCAL") == "1":
        env["GIT_ALLOW_PROTOCOL"] = "file:https"
    return sh(["git", *pre, *args], env=env, timeout=300, **kw)


def compose(*args, **kw):
    return sh(["docker", "compose", *args], **kw)


# ---------- request intake --------------------------------------------------
def read_request(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 4096:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            r = json.loads(f.read(4097))
    finally:
        os.close(fd)
    if not isinstance(r, dict) or r.get("action") not in ("check", "apply", "rollback", "config"):
        return None
    repo, branch, token = r.get("repo") or "", r.get("branch") or "main", r.get("token") or ""
    if not isinstance(repo, str) or not isinstance(branch, str) or not isinstance(token, str):
        return None
    if repo and not REPO_RE.fullmatch(repo):
        return None
    if not BRANCH_RE.fullmatch(branch) or ".." in branch or branch.endswith((".lock", "/")):
        return None
    if token and not TOKEN_RE.fullmatch(token):
        return None
    return {"id": str(r.get("id") or "")[:32], "action": r["action"], "repo": repo, "branch": branch, "token": token, "clear_token": bool(r.get("clear_token")), "force": bool(r.get("force"))}


# ---------- steps -----------------------------------------------------------
def sync(repo, branch):
    os.makedirs(WORK, mode=0o700, exist_ok=True)
    cur = ""
    if os.path.isdir(os.path.join(SRC, ".git")):
        cur = git(["-C", SRC, "remote", "get-url", "origin"], check=False, auth=False).stdout.strip()
    if cur != repo:
        shutil.rmtree(SRC, ignore_errors=True)
        os.makedirs(SRC)
        git(["init", "-q", SRC], auth=False)
        git(["-C", SRC, "remote", "add", "origin", repo], auth=False)
    git(["-C", SRC, "fetch", "--depth", "1", "origin", branch])
    git(["-C", SRC, "reset", "--hard", "-q", "FETCH_HEAD"], auth=False)
    git(["-C", SRC, "clean", "-fdxq"], auth=False)
    g = lambda *a: git(["-C", SRC, *a], auth=False).stdout.strip()
    return {"sha": g("rev-parse", "HEAD"), "subject": g("log", "-1", "--format=%s")[:200], "date": g("log", "-1", "--format=%cI"), "version": version(SRC)[0]}


def sanity():
    missing = [f for f in NEED if not os.path.isfile(os.path.join(SRC, f))]
    if missing:
        raise RuntimeError("فایل‌های ضروری در مخزن نیست: " + "، ".join(missing))
    code = [os.path.join(SRC, x) for x in ("core", "direct", "automation", "channels_", "inbox", "publishing", "insights", "crm", "jobs") if os.path.isdir(os.path.join(SRC, x))]
    sh([sys.executable, "-m", "compileall", "-q", "-f", *code])
    sh(["docker", "compose", "-f", os.path.join(SRC, "docker-compose.yml"), "--project-directory", ROOT, "config", "-q"]) if not NO_DOCKER else None


def backup():
    base = time.strftime("%Y%m%d-%H%M%S")
    name, n = base, 1
    while os.path.exists(os.path.join(BACK, name)):
        n += 1
        name = f"{base}-{n}"
    d = os.path.join(BACK, name)
    os.makedirs(d, mode=0o700)
    if not NO_DOCKER:
        log("پشتیبان پایگاه داده…")
        with gzip.open(os.path.join(d, "db.sql.gz"), "wb") as out:
            p = subprocess.run(["docker", "compose", "exec", "-T", "db", "pg_dump", "-U", "direct", "direct"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
            if p.returncode or not p.stdout:
                raise RuntimeError("پشتیبان پایگاه داده ممکن نشد؛ به‌روزرسانی انجام نشد")
            out.write(p.stdout)
    log("پشتیبان کد و تنظیمات…")
    sh(["tar", "czf", os.path.join(d, "code.tgz"), "-C", ROOT, "--exclude=./.update", "--exclude=./.git", "--exclude=./wa/node_modules", "--exclude=./frontend/node_modules", "."])
    os.chmod(os.path.join(d, "code.tgz"), 0o600)
    for old in sorted(os.listdir(BACK), key=lambda x: os.path.getmtime(os.path.join(BACK, x)))[:-KEEP_BACKUPS]:
        shutil.rmtree(os.path.join(BACK, old), ignore_errors=True)
    return name


def backups():
    out = []
    for n in sorted(os.listdir(BACK), key=lambda x: os.path.getmtime(os.path.join(BACK, x)), reverse=True) if os.path.isdir(BACK) else []:
        p = os.path.join(BACK, n, "code.tgz")
        if os.path.isfile(p):
            out.append({"name": n, "mb": round(os.path.getsize(p) / 1048576, 1), "db": os.path.isfile(os.path.join(BACK, n, "db.sql.gz"))})
    return out[:KEEP_BACKUPS]


def fix_modes():
    """A GitHub checkout may store scripts as 644; the `direct-panel` command and the systemd unit need them executable."""
    d = os.path.join(ROOT, "deploy")
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if n.endswith((".sh", ".py")):
            os.chmod(os.path.join(d, n), 0o755)
    for n in ("install.sh",):
        if os.path.isfile(os.path.join(ROOT, n)):
            os.chmod(os.path.join(ROOT, n), 0o755)


def put_files(frm):
    cmd = ["rsync", "-a", "--checksum", "--delete", "--safe-links", "--no-owner", "--no-group"] + [f"--exclude={e}" for e in EXCLUDES] + [frm.rstrip("/") + "/", ROOT + "/"]
    sh(cmd)
    fix_modes()


def digest(path):
    try:
        with open(path, "rb") as f:
            return __import__("hashlib").sha256(f.read()).hexdigest()
    except OSError:
        return ""


def restart(names):
    compose("build", "web", "worker", "wa") if "build" in names else None
    compose("up", "-d", "--force-recreate", *[n for n in names if n != "build"])


def healthy(wait=150):
    end = time.time() + wait
    while time.time() < end:
        r = subprocess.run(["docker", "compose", "exec", "-T", "web", "python", "-c", "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8000/login/',timeout=5).status)"],
                           cwd=ROOT, capture_output=True, text=True)
        if r.stdout.strip() == "200":
            time.sleep(15)                                   # catch a crash loop right after start
            run = subprocess.run(["docker", "compose", "ps", "--status", "running", "--services"], cwd=ROOT, capture_output=True, text=True).stdout.split()
            return all(s in run for s in ("web", "worker"))
        time.sleep(5)
    return False


def finish_ok(sha, subject):
    put_cfg(installed=sha, installed_at=now(), subject=subject)
    save(installed=sha, installed_at=now(), installed_subject=subject, installed_version=version(ROOT)[0], available=False)
    if os.path.isdir(os.path.join(ROOT, ".git")) and not NO_DOCKER:
        subprocess.run(["git", "add", "-A"], cwd=ROOT, capture_output=True)
        subprocess.run(["git", "-c", "user.name=updater", "-c", "user.email=updater@local", "commit", "-qm", f"update from github {sha[:10]}: {subject}"], cwd=ROOT, capture_output=True)


def do_apply(r, rollback_from=None):
    c = cfg()
    if rollback_from:
        save(phase="rollback", msg="بازگشت به نسخهٔ قبل…")
        tmp = tempfile.mkdtemp(dir=WORK)
        sh(["tar", "xzf", os.path.join(BACK, rollback_from, "code.tgz"), "-C", tmp])
        put_files(tmp)
        shutil.rmtree(tmp, ignore_errors=True)
        if not NO_DOCKER:
            restart(["build", "web", "worker", "wa", "caddy"])
            ok = healthy()
        else:
            ok = True
        save(phase="done" if ok else "failed", ok=ok, msg="به نسخهٔ قبل برگشت." if ok else "بازگشت انجام شد ولی سرویس سالم بالا نیامد؛ لاگ را ببینید.")
        return
    save(phase="fetching", msg="دریافت آخرین نسخه از GitHub…", ok=None)
    info = sync(c["repo"], c["branch"])
    save(remote=info["sha"], remote_subject=info["subject"], remote_at=info["date"], remote_version=info["version"], checked_at=now())
    if not newer(info["sha"], c.get("installed")) and not r["force"]:
        save(phase="uptodate", ok=True, msg="نسخهٔ شما همین حالا به‌روز است.")
        return
    save(phase="checking", msg="بررسی فایل‌های نسخهٔ جدید…")
    sanity()
    save(phase="backup", msg="گرفتن پشتیبان پیش از به‌روزرسانی…")
    name = backup()
    save(backups=backups(), last_backup=name)
    caddy_before = digest(os.path.join(ROOT, "Caddyfile"))
    try:
        save(phase="building", msg="کپی فایل‌ها و ساخت نسخهٔ جدید (چند دقیقه)…")
        put_files(SRC)
        if NO_DOCKER:
            finish_ok(info["sha"], info["subject"]); save(phase="done", ok=True, msg="انجام شد."); return
        compose("pull", "--ignore-buildable", "--ignore-pull-failures", check=False)   # fresh caddy/postgres/... images
        compose("build", "--pull", "web", "worker", "wa")
        save(phase="restarting", msg="راه‌اندازی مجدد سرویس‌ها…")
        compose("up", "-d", "--remove-orphans")                       # recreates only services whose image or config changed
        names = ["web", "worker", "wa"] + (["caddy"] if digest(os.path.join(ROOT, "Caddyfile")) != caddy_before else [])
        compose("up", "-d", "--force-recreate", *names)
        save(phase="verifying", msg="بررسی سلامت پنل…")
        if not healthy():
            raise RuntimeError("پنل بعد از به‌روزرسانی سالم بالا نیامد")
    except Exception as e:  # noqa: BLE001 - any failure -> put the old code back
        log(f"خطا: {e}")
        save(phase="rollback", msg="خطا پیش آمد؛ بازگشت خودکار به نسخهٔ قبل…")
        try:
            do_apply(r, rollback_from=name)
        finally:
            save(phase="rolled_back", ok=False, msg=f"به‌روزرسانی ناموفق بود و نسخهٔ قبل برگردانده شد ({clean(e)[:160]}). پشتیبان دیتابیس: {name}")
        return
    finish_ok(info["sha"], info["subject"])
    save(phase="done", ok=True, installed=info["sha"], msg="به‌روزرسانی انجام شد.")


def handle(r):
    global TOKEN
    c = cfg()
    if r["repo"]:
        c = put_cfg(repo=r["repo"], branch=r["branch"])
    if r["clear_token"]:
        c = put_cfg(token="")
    if r["token"]:
        c = put_cfg(token=r["token"])
    TOKEN = c.get("token") or ""
    save(id=r["id"], repo=c.get("repo", ""), branch=c.get("branch", "main"), has_token=bool(TOKEN), installed=c.get("installed", ""), installed_at=c.get("installed_at", ""), installed_subject=c.get("subject", ""),
         installed_version=version(ROOT)[0],
         backups=backups(), log=[])
    if r["action"] == "config":
        save(phase="idle", ok=True, msg="تنظیمات ذخیره شد.")
        return
    if not c.get("repo"):
        save(phase="failed", ok=False, msg="آدرس مخزن GitHub تنظیم نشده است.")
        return
    try:
        if r["action"] == "check":
            save(phase="fetching", msg="بررسی نسخهٔ جدید…", ok=None)
            info = sync(c["repo"], c["branch"])
            new = newer(info["sha"], c.get("installed"))
            save(remote=info["sha"], remote_subject=info["subject"], remote_at=info["date"], remote_version=info["version"], checked_at=now(), phase="idle", ok=True,
                 msg=f"نسخهٔ {info['version'] or 'جدید'} آماده است." if new else "نسخهٔ شما به‌روز است.", available=new)
        elif r["action"] == "apply":
            do_apply(r)
        elif r["action"] == "rollback":
            b = backups()
            if not b:
                save(phase="failed", ok=False, msg="پشتیبانی برای بازگشت وجود ندارد.")
            else:
                do_apply(r, rollback_from=b[0]["name"])
    except Exception as e:  # noqa: BLE001
        log(f"خطا: {e}")
        save(phase="failed", ok=False, msg=f"انجام نشد: {clean(e)[:200]}")
    save(backups=backups())


def prepare():
    for p in (PRIV, IPC, INBOX, WORK, BACK):
        os.makedirs(p, exist_ok=True)
    os.chmod(PRIV, 0o700); os.chmod(WORK, 0o700); os.chmod(BACK, 0o700)
    os.chmod(IPC, 0o755); os.chmod(INBOX, 0o1777)        # the panel (uid 10001) may add files, never read others


def cli(argv):
    """update.py cli <check|apply|rollback|config> [--repo URL] [--branch B] [--token T] [--force]  -> prints progress, exit 0 when ok."""
    import argparse
    a = argparse.ArgumentParser(prog="update.py cli")
    a.add_argument("action", choices=("check", "apply", "rollback", "config"))
    a.add_argument("--repo", default=""); a.add_argument("--branch", default="main"); a.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    a.add_argument("--force", action="store_true"); a.add_argument("--installed", default="", help="record this commit as installed (used by the installer)")
    o = a.parse_args(argv)
    prepare()
    lock = open(LOCK, "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another update is running", file=sys.stderr); return 2
    r = {"id": "cli", "action": o.action, "repo": o.repo, "branch": o.branch or "main", "token": o.token, "clear_token": False, "force": o.force}
    if o.repo and not REPO_RE.fullmatch(o.repo) or not BRANCH_RE.fullmatch(r["branch"]) or (o.token and not TOKEN_RE.fullmatch(o.token)):
        print("invalid repo / branch / token", file=sys.stderr); return 2
    if o.installed:
        put_cfg(installed=o.installed, installed_at=now())
    try:
        with open(STATE) as f:
            S.update(json.load(f))
    except (OSError, ValueError):
        pass
    seen = [0]
    real = save
    def echo(**kw):
        real(**kw)
        for line in S.get("log", [])[seen[0]:]:
            print(line)
        seen[0] = len(S.get("log", []))
        if kw.get("msg"):
            print(">>", kw["msg"])
    globals()["save"] = echo
    handle(r)
    return 0 if S.get("ok") is not False and S.get("phase") not in ("failed", "rolled_back") else 1


def run():
    prepare()
    lock = open(LOCK, "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                                             # another run is in progress and will see the new file
    try:
        with open(STATE) as f:
            S.update(json.load(f))
    except (OSError, ValueError):
        pass
    for _ in range(20):
        names = sorted(n for n in os.listdir(INBOX) if n.endswith(".json") and not n.startswith("."))
        if not names:
            break
        for n in names:
            p = os.path.join(INBOX, n)
            try:
                r = read_request(p)
            except (OSError, ValueError):
                r = None
            try:
                os.unlink(p)
            except OSError:
                pass
            if r:
                handle(r)
            else:
                save(phase="failed", ok=False, msg="درخواست نامعتبر بود و نادیده گرفته شد.")
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[2:]) if len(sys.argv) > 1 and sys.argv[1] == "cli" else run())
