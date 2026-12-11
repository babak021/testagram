#!/usr/bin/env bash
# One-line installer / نصب با یک خط:
#   bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh)
#   bash <(curl -fsSL https://raw.githubusercontent.com/babak021/testagram/main/install.sh) --lang fa --domain panel.example.com
# Downloads the panel into /opt/direct-panel (override: --dir) and starts the real installer (deploy/install.sh).
# A private repository: add  --github-token TOKEN  (or env GITHUB_TOKEN)  and use the git URL form of --repo.
set -Eeuo pipefail
REPO=${DIRECT_REPO:-}; BRANCH=${DIRECT_BRANCH:-main}; DIR=${DIRECT_DIR:-/opt/direct-panel}; TOKEN=${GITHUB_TOKEN:-}
pass=()
while [ $# -gt 0 ]; do
  case $1 in
    --repo) REPO=$2; shift 2;; --repo=*) REPO=${1#*=}; shift;;
    --branch) BRANCH=$2; shift 2;; --branch=*) BRANCH=${1#*=}; shift;;
    --dir) DIR=$2; shift 2;; --dir=*) DIR=${1#*=}; shift;;
    --github-token) TOKEN=$2; pass+=("$1" "$2"); shift 2;;
    *) pass+=("$1"); shift;;
  esac
done
[ "$(id -u)" = 0 ] || { command -v sudo >/dev/null && exec sudo -E bash "$0" "$@" ; echo "Run as root / با root اجرا کنید" >&2; exit 1; }
[ -n "$REPO" ] || { echo "Set the repository:  --repo https://github.com/babak021/testagram   /   آدرس مخزن را بدهید" >&2; exit 2; }
case $REPO in https://github.com/*) ;; git@github.com:*) ;; *) echo "Only github.com repositories are accepted." >&2; exit 2;; esac
REPO=${REPO%.git}
if ! command -v git >/dev/null; then
  DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git ca-certificates curl \
    || { command -v dnf >/dev/null && dnf install -y -q git curl; } || { command -v yum >/dev/null && yum install -y -q git curl; }
fi
auth=(); [ -z "$TOKEN" ] || auth=(-c "http.extraHeader=Authorization: Basic $(printf 'x-access-token:%s' "$TOKEN" | base64 -w0)")
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" "${auth[@]}" fetch --depth 1 origin "$BRANCH" && git -C "$DIR" reset --hard -q FETCH_HEAD
else
  [ ! -e "$DIR" ] || [ -z "$(ls -A "$DIR" 2>/dev/null)" ] || { echo "$DIR exists and is not empty" >&2; exit 1; }
  git "${auth[@]}" clone -q --depth 1 --branch "$BRANCH" "$REPO" "$DIR"
fi
git -C "$DIR" remote set-url origin "$REPO"            # never keep the token in .git/config
exec bash "$DIR/deploy/install.sh" "${pass[@]}"
