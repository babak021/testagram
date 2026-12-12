#!/usr/bin/env bash
# One-line installer / نصب با یک خط  (as root / با root):
#   bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh)
#   bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --lang fa --domain panel.example.com
# Downloads the newest SIGNED release (tag vX.Y.Z) of the official repository into /opt/direct-panel (override: --dir),
# verifies its SSH signature and SHA-256 tree checksum, then starts the real installer (deploy/install.sh).
set -Eeuo pipefail
REPO=https://github.com/babak021/testagram
SIGNER='release@direct-panel namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGj+/3JFd//MddBqziqB16OoO1eEEP78ngFrfYqcuDN1'
if [ "$(id -u)" != 0 ]; then
  # re-run with the ORIGINAL arguments; a script read from a pipe / <(curl) cannot be re-opened by sudo
  [ -f "$0" ] && command -v sudo >/dev/null && exec sudo -E bash "$0" "$@"
  echo "Run as root / با root اجرا کنید:  sudo -i  then run the same command again" >&2; exit 1
fi
DIR=${DIRECT_DIR:-/opt/direct-panel}; TOKEN=${GITHUB_TOKEN:-}
pass=()
while [ $# -gt 0 ]; do
  case $1 in
    --dir) DIR=$2; shift 2;; --dir=*) DIR=${1#*=}; shift;;
    --repo|--branch|--repo=*|--branch=*) echo "--repo/--branch were removed: only signed releases of $REPO are installed" >&2; exit 2;;
    --github-token) TOKEN=$2; pass+=("$1" "$2"); shift 2;;
    *) pass+=("$1"); shift;;
  esac
done
if ! command -v git >/dev/null || ! command -v python3 >/dev/null; then
  DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git python3 ca-certificates curl \
    || { command -v dnf >/dev/null && dnf install -y -q git python3 curl; } || { command -v yum >/dev/null && yum install -y -q git python3 curl; }
fi
auth=(); [ -z "$TOKEN" ] || auth=(-c "http.extraHeader=Authorization: Basic $(printf 'x-access-token:%s' "$TOKEN" | base64 -w0)")
TAG=$(git "${auth[@]}" ls-remote --tags --refs "$REPO" 'refs/tags/v*' | sed 's#.*refs/tags/##' | grep -E '^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$' | sort -V | tail -n1 || true)
[ -n "$TAG" ] || { echo "No signed release (vX.Y.Z) found in $REPO" >&2; exit 1; }
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" "${auth[@]}" fetch -q --depth 1 --no-tags origin "+refs/tags/$TAG:refs/tags/$TAG" && git -C "$DIR" reset --hard -q "refs/tags/$TAG^{commit}"
else
  [ ! -e "$DIR" ] || [ -z "$(ls -A "$DIR" 2>/dev/null)" ] || { echo "$DIR exists and is not empty" >&2; exit 1; }
  git "${auth[@]}" -c advice.detachedHead=false clone -q --depth 1 --branch "$TAG" "$REPO" "$DIR"
fi
git -C "$DIR" remote set-url origin "$REPO"            # never keep the token in .git/config
SIG=$(mktemp); trap 'rm -f "$SIG"' EXIT; printf '%s\n' "$SIGNER" >"$SIG"
# verification uses ONLY this script's own key and code, never anything from the download
fail() { echo "Release $TAG failed verification ($1); NOT installing." >&2; exit 1; }
git -C "$DIR" -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$SIG" verify-tag "$TAG" >/dev/null 2>&1 || fail signature
TAGOBJ=$(git -C "$DIR" cat-file tag "$TAG")
grep -qx "tag $TAG" <<<"$TAGOBJ" || fail "tag name"
WANT=$(printf '%s\n' "$TAGOBJ" | sed -n 's/^sha256: \([0-9a-f]\{64\}\)$/\1/p' | head -n1)
HAVE=$(python3 - "$DIR" <<'PY'
import hashlib, os, sys
d = sys.argv[1]; h = hashlib.sha256()
for root, dirs, files in os.walk(d):
    dirs[:] = sorted(x for x in dirs if not (root == d and x == ".git"))
    for n in sorted(files + [x for x in dirs if os.path.islink(os.path.join(root, x))]):
        p = os.path.join(root, n); h.update(os.path.relpath(p, d).encode() + b"\0")
        if os.path.islink(p): h.update(b"L" + os.readlink(p).encode())
        else: h.update(hashlib.sha256(open(p, "rb").read()).digest())
print(h.hexdigest())
PY
)
[ -n "$WANT" ] && [ "$WANT" = "$HAVE" ] || fail "sha256 checksum"
echo "verified release $TAG"
exec bash "$DIR/deploy/install.sh" "${pass[@]}"
