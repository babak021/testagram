"""Panel side of the updater. The hardened containers cannot run docker/git, so the panel only drops a request file into a shared folder;
`deploy/update.py` (root, started by systemd) validates it again, does the work and writes state.json back."""
import json
import os
import re
import secrets

IPC = os.environ.get("UPDATE_DIR", "/srv/update")
REPO_RE = re.compile(r"https://github\.com/[A-Za-z0-9._-]{1,39}/[A-Za-z0-9._-]{1,100}")
BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,59}")


def clean_repo(v):
    v = (v or "").strip().rstrip("/")
    if v.endswith(".git"):
        v = v[:-4]
    return v if REPO_RE.fullmatch(v) else ""


def clean_branch(v):
    v = (v or "main").strip()
    return v if BRANCH_RE.fullmatch(v) and ".." not in v and not v.endswith((".lock", "/")) else ""


def available():
    return os.path.isdir(os.path.join(IPC, "inbox"))


def request(action, repo="", branch="main", token="", clear_token=False, force=False):
    """-> request id. Written 0600 under a temp name, then renamed into inbox/ (the host never sees half a file)."""
    rid = secrets.token_hex(8)
    tmp = os.path.join(IPC, "inbox", f".{rid}.tmp")      # inbox is the only folder the panel may write to; dot files are ignored by the host
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"id": rid, "action": action, "repo": repo, "branch": branch, "token": token, "clear_token": clear_token, "force": force}, f)
    os.replace(tmp, os.path.join(IPC, "inbox", f"{rid}.json"))
    return rid


def state():
    try:
        fd = os.open(os.path.join(IPC, "state.json"), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            raw = f.read(300_000)
        st = json.loads(raw)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}
