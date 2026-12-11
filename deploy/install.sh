#!/usr/bin/env bash
# Direct panel installer (Ubuntu / Debian). Interactive or fully scripted. Safe to re-run: an existing install is only repaired.
#   sudo bash deploy/install.sh                       # asks everything it needs
#   sudo bash deploy/install.sh --lang fa --domain panel.example.com --admin-user admin
# Run  bash deploy/install.sh --help  for every option.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck source=deploy/lib.sh
. "$ROOT/deploy/lib.sh"

usage() {
  cat <<'EOF'
Direct panel installer / نصب‌کنندهٔ پنل دایرکت

  sudo bash deploy/install.sh [options]

  --lang en|fa            installer language / زبان نصب‌کننده
  --domain HOST           panel domain (HTTPS certificate is issued automatically) or this server's IP
  --tz ZONE               time zone, e.g. Asia/Tehran
  --page-name NAME        brand name shown in the panel
  --admin-user NAME       admin username          (password: env DIRECT_ADMIN_PASSWORD, or typed when asked)
  --zernio-key KEY        Zernio API key (Instagram)   (or env DIRECT_ZERNIO_KEY)
  --ai-url URL --ai-model NAME   OpenAI-compatible model for analytics/AI replies (key: env DIRECT_AI_KEY)
  --tg-token TOKEN        Telegram bot token           (or env DIRECT_TG_TOKEN)
  --github-token TOKEN    read-only token for updates from a private repo (or env GITHUB_TOKEN)
  --http-port N --https-port N   host ports (default 80 / 443; a domain needs the defaults)
  --docker-mirror URL     Docker registry mirror for servers that cannot reach Docker Hub
  --no-updater            do not set up the in-panel updater
  --no-firewall           do not touch ufw
  --yes                   never ask; use flags/env and defaults (for scripts)
  --force                 continue even if the connectivity checks fail
  -h, --help

Secrets are better given by environment variables than flags (flags are visible in `ps`).
EOF
}

# ------------------------------------------------------------------ options
DOMAIN=${DIRECT_DOMAIN:-}; TZ_NAME=${DIRECT_TZ:-}; PAGE_NAME=${DIRECT_PAGE_NAME:-}; ADMIN_USER=${DIRECT_ADMIN_USER:-}
ADMIN_PASS=${DIRECT_ADMIN_PASSWORD:-}; ZERNIO_KEY=${DIRECT_ZERNIO_KEY:-}; AI_URL=${DIRECT_AI_URL:-}; AI_MODEL=${DIRECT_AI_MODEL:-}
AI_KEY=${DIRECT_AI_KEY:-}; TG_TOKEN=${DIRECT_TG_TOKEN:-}; GH_TOKEN=${GITHUB_TOKEN:-}; HTTP_PORT=${DIRECT_HTTP_PORT:-}; HTTPS_PORT=${DIRECT_HTTPS_PORT:-}
MIRROR=${DIRECT_DOCKER_MIRROR:-}; NO_UPDATER=0; NO_FIREWALL=0; ASSUME_YES=0; FORCE=0; LANG_UI=${DIRECT_LANG:-}
GENERATED_PASS=0; NO_UPDATER_REASON=

args=("$@")
while [ $# -gt 0 ]; do
  a=$1
  case $a in --*=*) set -- "${a%%=*}" "${a#*=}" "${@:2}";; esac
  opt=$1; need() { [ $# -ge 2 ] || { echo "missing value for $opt" >&2; exit 2; }; }
  case $opt in
    --lang) need "$@"; LANG_UI=$2; shift;;            --domain) need "$@"; DOMAIN=$2; shift;;
    --tz) need "$@"; TZ_NAME=$2; shift;;              --page-name) need "$@"; PAGE_NAME=$2; shift;;
    --admin-user) need "$@"; ADMIN_USER=$2; shift;;   --admin-password) need "$@"; ADMIN_PASS=$2; shift;;
    --zernio-key) need "$@"; ZERNIO_KEY=$2; shift;;   --ai-url) need "$@"; AI_URL=$2; shift;;
    --ai-model) need "$@"; AI_MODEL=$2; shift;;       --ai-key) need "$@"; AI_KEY=$2; shift;;
    --tg-token) need "$@"; TG_TOKEN=$2; shift;;       --github-token) need "$@"; GH_TOKEN=$2; shift;;
    --http-port) need "$@"; HTTP_PORT=$2; shift;;     --https-port) need "$@"; HTTPS_PORT=$2; shift;;
    --docker-mirror) need "$@"; MIRROR=$2; shift;;
    --repo|--branch|--dir) need "$@"; shift;;          # consumed by the bootstrap (install.sh at the repo root)
    --no-updater) NO_UPDATER=1;; --no-firewall) NO_FIREWALL=1;; --yes|-y) ASSUME_YES=1;; --force) FORCE=1;;
    -h|--help) usage; exit 0;;
    *) echo "unknown option: $opt  (see --help)" >&2; exit 2;;
  esac
  shift
done

# ------------------------------------------------------------------ root, logging, interactivity
if [ "$(id -u)" != 0 ]; then
  command -v sudo >/dev/null && exec sudo -E bash "$ROOT/deploy/install.sh" "${args[@]}"
  LANG_UI=en; die need_root
fi
LOG=/var/log/direct-panel-install.log
: >>"$LOG"; chmod 600 "$LOG"
exec > >(tee -a "$LOG") 2>&1
trap 'rc=$?; printf "\n%s✘ failed at line %s (exit %s). Full log: %s%s\n" "$C_R" "$LINENO" "$rc" "$LOG" "$C_0" >&2' ERR

INTERACTIVE=1
{ [ "$ASSUME_YES" = 1 ] || ! tty_ok; } && INTERACTIVE=0
if [ -z "$LANG_UI" ]; then
  if [ "$INTERACTIVE" = 1 ]; then
    read -r -p "Language / زبان  [1] English  [2] فارسی : " _l </dev/tty || _l=1
    case ${_l:-1} in 2|fa|FA|f) LANG_UI=fa;; *) LANG_UI=en;; esac
  else LANG_UI=en; fi
fi
case $LANG_UI in en|fa) ;; *) LANG_UI=en;; esac

printf '\n%s%s%s\n' "$C_B" "$(t title)" "$C_0"
dim ua_log "$LOG"

# ------------------------------------------------------------------ checks
# shellcheck disable=SC1091
. /etc/os-release 2>/dev/null || true
ARCH=$(uname -m); RAM_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo); DISK_GB=$(df -Pk "$ROOT" | awk 'NR==2{print int($4/1048576)}')
CPUS=$(nproc 2>/dev/null || echo 1)
ok chk_os "${PRETTY_NAME:-linux}" "$CPUS" "$RAM_MB" "$DISK_GB"
case ${ID:-}${ID_LIKE:-} in *debian*|*ubuntu*|*rhel*|*fedora*|*centos*) ;; *) warn warn_os;; esac
case $ARCH in x86_64|aarch64|arm64) ;; *) die bad_arch "$ARCH";; esac
[ "$RAM_MB" -ge 1500 ] || warn low_ram "$RAM_MB"
[ "$DISK_GB" -ge 5 ] || die low_disk "$DISK_GB"
[ -d /run/systemd/system ] || NO_UPDATER_REASON="no systemd"

reach() { curl -sS -o /dev/null -I --max-time 12 "$1" >/dev/null 2>&1; }
check_net() {
  local bad=0 u list=(https://github.com https://pypi.org https://registry.npmjs.org)
  [ -n "$MIRROR" ] || list+=(https://registry-1.docker.io/v2/)
  for u in "${list[@]}"; do reach "$u" || { warn no_net "$u"; bad=1; }; done
  [ "$bad" = 0 ] || [ "$FORCE" = 1 ] || exit 1
}

# ------------------------------------------------------------------ packages & docker
install_pkgs() {
  local need=() c
  for c in git curl rsync openssl python3 tar gzip; do command -v "$c" >/dev/null || need+=("$c"); done
  [ "${#need[@]}" -eq 0 ] && return 0
  step pkgs
  if command -v apt-get >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=180 update -qq
    DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=180 install -y -qq "${need[@]}" ca-certificates
  elif command -v dnf >/dev/null; then dnf install -y -q "${need[@]}"
  elif command -v yum >/dev/null; then yum install -y -q "${need[@]}"
  else echo "Install these packages and run again: ${need[*]}" >&2; exit 1; fi
}

set_mirror() {
  [ -n "$MIRROR" ] || return 0
  python3 - "$MIRROR" <<'PY'
import json, os, sys
p = "/etc/docker/daemon.json"
d = json.load(open(p)) if os.path.exists(p) and os.path.getsize(p) else {}
m = d.setdefault("registry-mirrors", [])
if sys.argv[1] not in m:
    m.insert(0, sys.argv[1])
os.makedirs("/etc/docker", exist_ok=True)
json.dump(d, open(p, "w"), indent=2)
PY
  systemctl restart docker 2>/dev/null || service docker restart || true
  ok mirror_set "$MIRROR"
}

ensure_docker() {
  if ! command -v docker >/dev/null; then
    step docker_inst
    if ! { curl -fsSL --max-time 90 https://get.docker.com -o /tmp/get-docker.sh && sh /tmp/get-docker.sh; }; then
      command -v apt-get >/dev/null || die docker_fail
      DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=180 install -y -qq docker.io docker-compose-v2 \
        || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-plugin || die docker_fail
    fi
  fi
  systemctl enable --now docker >/dev/null 2>&1 || service docker start >/dev/null 2>&1 || true
  if ! docker compose version >/dev/null 2>&1 && command -v apt-get >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-compose-v2 2>/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-compose-plugin 2>/dev/null || true
  fi
  set_mirror
  local n=0; until docker info >/dev/null 2>&1; do n=$((n + 1)); [ "$n" -gt 20 ] && die docker_fail; sleep 2; done
  docker compose version >/dev/null 2>&1 || die docker_fail
  ok docker_ok "$(docker version --format '{{.Server.Version}}' 2>/dev/null || echo ok)"
}

port_busy() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q .; }
is_ip() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || [ "$1" = localhost ]; }
slug()  { basename "$ROOT" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9\n_-' '_' | sed 's/^[_-]*//'; }
v_opt_key() { v_opt "$1" v_key; }; v_opt_url() { v_opt "$1" v_url; }; v_opt_tg() { v_opt "$1" v_tgtoken; }

# ------------------------------------------------------------------ questions
collect() {
  say intro
  local tzdef; tzdef=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo Asia/Tehran)
  dim h_domain
  ask DOMAIN q_domain "$(public_ip)" 0 v_domain
  v_domain "${DOMAIN:-}" || exit 1
  ask TZ_NAME q_tz "$tzdef" 0 v_tz
  v_tz "$TZ_NAME" || exit 1
  # no admin questions: the first visit to the panel opens the super-admin setup page (/setup/).
  # Unattended installs may still pre-create it with --admin-user and DIRECT_ADMIN_PASSWORD.
  if [ -n "$ADMIN_USER" ]; then
    v_user "$ADMIN_USER" || exit 1
    [ -n "$ADMIN_PASS" ] && { v_pass "$ADMIN_PASS" || exit 1; }
    [ -n "$ADMIN_PASS" ] || { ADMIN_PASS="$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-14)aA1!"; GENERATED_PASS=1; }
  fi
  dim h_zernio; ask ZERNIO_KEY q_zernio "" 1 v_opt_key
  dim h_ai;     ask AI_URL q_ai_url "" 0 v_opt_url
  if [ -n "$AI_URL" ]; then ask AI_MODEL q_ai_model "" 0 v_name; ask AI_KEY q_ai_key "" 1; fi
  ask TG_TOKEN q_tg "" 1 v_opt_tg
  ask GH_TOKEN q_ghtoken "" 1 v_opt_key
}

# ------------------------------------------------------------------ install steps
write_env() {
  step env_write
  local host=$DOMAIN pub acme=internal site=$DOMAIN
  if is_ip "$host"; then site="https://$host"; else acme=acme; fi
  if [ "$HTTPS_PORT" = 443 ]; then pub="https://$host"; else pub="https://$host:$HTTPS_PORT"; fi
  (umask 077; cat >.env <<EOF
# Created by the installer on $(date -u +%FT%TZ). Secrets live only here (root, mode 600). Never commit or share this file.
COMPOSE_PROJECT_NAME=$PROJECT
SECRET_KEY=$(rand_hex 32)
FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
DB_PASSWORD=$(rand_hex 24)
WA_SECRET=$(rand_hex 32)
SETUP_TOKEN=$(rand_hex 16)
ADMIN_PATH=panel-$(rand_hex 8)
ZERNIO_API_KEY=
ZERNIO_WEBHOOK_SECRET=
SITE_ADDRESS=$site
CADDY_TLS=$acme
DEFAULT_SNI=$host
PUBLIC_URL=$pub
HOST_HTTP_PORT=$HTTP_PORT
HOST_HTTPS_PORT=$HTTPS_PORT
TIME_ZONE=$TZ_NAME
DEBUG=0
EOF
  )
  chmod 600 .env
}
envv() { grep -m1 "^$1=" .env | cut -d= -f2- || true; }

compose_up() {
  step building
  local n=0
  until docker compose up -d --build; do n=$((n + 1)); [ "$n" -ge 3 ] && return 1; echo "retry $n/2 …"; sleep 10; done
}

wait_web() {
  step waiting
  local i code
  for _ in $(seq 1 100); do
    code=$(docker compose exec -T web python -c "
import urllib.request as u, urllib.error as e
try: print(u.urlopen('http://127.0.0.1:8000/login/', timeout=4).status)
except e.HTTPError as x: print(x.code)
except Exception: print(0)" 2>/dev/null || echo 0)
    [ "${code:-0}" -ge 200 ] && [ "${code:-0}" -lt 500 ] && return 0
    sleep 3
  done
  return 1
}

# cfg_run <ok-key|-> <fail-key|-> <args…>: secrets travel through the environment, never argv
cfg_run() {
  local okk=$1 failk=$2 out; shift 2
  if out=$(DIRECT_ADMIN_PASSWORD="$ADMIN_PASS" DIRECT_AI_KEY="$AI_KEY" DIRECT_TG_TOKEN="$TG_TOKEN" \
       docker compose exec -T -e DIRECT_ADMIN_PASSWORD -e DIRECT_AI_KEY -e DIRECT_TG_TOKEN web python manage.py configure "$@" 2>&1); then
    [ "$okk" = - ] || ok "$okk"; return 0
  fi
  warn "$failk" "$(printf '%s' "$out" | tail -n1 | cut -c1-160)"; return 1
}

configure_panel() {
  local public=1; is_ip "$DOMAIN" && public=0
  if [ -n "$ADMIN_USER" ]; then cfg_run adm_made adm_fail --admin-user "$ADMIN_USER" --admin-password "" --page-name "$PAGE_NAME" || ADMIN_USER=; fi
  if [ -n "$AI_URL" ] && [ -n "$AI_MODEL" ]; then cfg_run ai_ok cfg_fail --ai-url "$AI_URL" --ai-model "$AI_MODEL" || true; fi
  if [ -n "$ZERNIO_KEY" ]; then
    if [ "$public" = 1 ]; then cfg_run zer_ok zer_fail --zernio-key "$ZERNIO_KEY" --webhook || true
    else cfg_run zer_ok zer_fail --zernio-key "$ZERNIO_KEY" || true; warn dns_ipmode; fi
  fi
  if [ -n "$TG_TOKEN" ]; then
    if [ "$public" = 1 ]; then cfg_run tg_ok tg_fail --tg-token "$TG_TOKEN" || true; else warn dns_ipmode; fi
  fi
}

FW_ADDED=
setup_firewall() {
  [ "$NO_FIREWALL" = 1 ] && return 0
  local ports="$HTTP_PORT $HTTPS_PORT" p
  if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
    for p in $ports; do
      ufw status | grep -Eq "^$p(/tcp)? +ALLOW" && continue
      ufw allow "$p/tcp" comment direct-panel >/dev/null && FW_ADDED="$FW_ADDED $p"
    done
    ok fw_open "$ports"
  else warn fw_skip "$ports"; fi
}

write_meta() {
  (umask 077; cat >"$ROOT/.install-meta" <<EOF
ROOT="$ROOT"
PROJECT="$PROJECT"
UNIT="$(updater_unit)"
LANG_UI="$LANG_UI"
HTTP_PORT="$HTTP_PORT"
HTTPS_PORT="$HTTPS_PORT"
FW_ADDED="${FW_ADDED# }"
INSTALLED_AT="$(date -u +%FT%TZ)"
EOF
  )
}

updater_unit() { [ "$(basename "$ROOT")" = direct ] && echo direct-update || echo "direct-update-$(slug)"; }

repo_url() {
  local u; u=$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)
  u=${u%.git}; u=${u/#git@github.com:/https:\/\/github.com\/}; u=${u/#https:\/\/*@github.com\//https:\/\/github.com\/}
  [[ $u =~ ^https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] && echo "$u" || true
}

setup_updater() {
  [ "$NO_UPDATER" = 1 ] && return 0
  [ -z "$NO_UPDATER_REASON" ] || { warn upd_skip "$NO_UPDATER_REASON"; return 0; }
  local url sha br; url=$(repo_url)
  [ -n "$url" ] || { warn upd_skip "origin is not a github.com URL"; return 0; }
  sha=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || true); br=$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)
  [ "$br" = HEAD ] && br=main
  if GITHUB_TOKEN=$GH_TOKEN DIRECT_ROOT="$ROOT" python3 "$ROOT/deploy/update.py" cli config --repo "$url" --branch "$br" --installed "$sha" >/dev/null 2>&1; then ok upd_ok
  else warn upd_skip "config failed"; fi
}

dns_check() {
  is_ip "$DOMAIN" && return 0
  local want have; want=$(public_ip); have=$(getent ahostsv4 "$DOMAIN" 2>/dev/null | awk 'NR==1{print $1}')
  if [ -z "$have" ]; then warn dns_none "$DOMAIN"
  elif [ -n "$want" ] && [ "$have" != "$want" ]; then warn dns_warn "$DOMAIN" "$have" "$want"; fi
}

summary() {
  local url; url=$(envv PUBLIC_URL)
  printf '\n%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n' "$C_G" "$C_0"
  printf '%s %s%s\n\n' "$C_G$C_B" "$(t finished)" "$C_0"
  printf '  %-30s %s\n' "$(t d_open):" "$url/"
  if [ -n "$ADMIN_USER" ]; then
    printf '  %-30s %s\n' "$(t d_admin):" "$ADMIN_USER"
    [ "$GENERATED_PASS" = 1 ] && printf '  %-30s %s   (shown once)\n' "Password:" "$ADMIN_PASS"
  else printf '  %-30s %s\n' "$(t d_setup):" "$url/setup/?t=$(envv SETUP_TOKEN)"; fi
  printf '\n  %s\n  %s\n' "$(t d_secrets "$ROOT")" "$(t d_next)"
  printf '\n  %s%s%s\n' "$C_B" "$(t d_cmds)" "$C_0"
  local k; for k in c_status c_logs c_update c_backup c_restore c_uninstall; do printf '    direct-panel %s\n' "$(t "$k")"; done
  printf '%s━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n' "$C_G" "$C_0"
}

# ------------------------------------------------------------------ main
PROJECT=$(slug); [ -n "$PROJECT" ] || PROJECT=direct
install_pkgs
# MODE: fresh (no .env) | resume (.env written but the install never finished: no .install-meta) | repair (finished install)
MODE=fresh
if [ -f .env ]; then if [ -f .install-meta ]; then MODE=repair; else MODE=resume; fi; fi
if [ "$MODE" != fresh ]; then
  HTTP_PORT=$(envv HOST_HTTP_PORT); HTTP_PORT=${HTTP_PORT:-80}; HTTPS_PORT=$(envv HOST_HTTPS_PORT); HTTPS_PORT=${HTTPS_PORT:-443}
  DOMAIN=$(envv DEFAULT_SNI); TZ_NAME=$(envv TIME_ZONE); PROJECT=$(envv COMPOSE_PROJECT_NAME); PROJECT=${PROJECT:-$(slug)}
  FW_ADDED=; [ -f .install-meta ] && FW_ADDED=$(grep -m1 '^FW_ADDED=' .install-meta | cut -d'"' -f2)
fi
case $MODE in
  repair) say existing "$ROOT"; ADMIN_USER=;;
  resume) say resuming; check_net; collect;;
  fresh)
    HTTP_PORT=${HTTP_PORT:-80}; HTTPS_PORT=${HTTPS_PORT:-443}
    v_port "$HTTP_PORT" && v_port "$HTTPS_PORT" || exit 1
    check_net
    collect
    if ! is_ip "$DOMAIN" && { [ "$HTTP_PORT" != 80 ] || [ "$HTTPS_PORT" != 443 ]; }; then warn domain_ports; HTTP_PORT=80; HTTPS_PORT=443; fi
    for p in $HTTP_PORT $HTTPS_PORT; do port_busy "$p" && die port_busy "$p"; done
    dns_check;;
esac
ensure_docker
[ "$MODE" != fresh ] || write_env
bash "$ROOT/deploy/install-updater.sh" >/dev/null 2>&1 || mkdir -p "$ROOT/.update/ipc/inbox"   # the compose mount needs the folder even without systemd
compose_up || { printf '\n'; die build_fail; }
wait_web || { say unhealthy; docker compose logs --tail=40 web 2>&1 || true; exit 1; }
ok healthy
if [ "$MODE" != repair ]; then configure_panel; setup_firewall; setup_updater; fi
chmod +x "$ROOT/deploy/panel.sh"
cur=$(readlink -f /usr/local/bin/direct-panel 2>/dev/null || true)
if [ -z "$cur" ] || [ ! -e "$cur" ] || [ "$cur" = "$ROOT/deploy/panel.sh" ]; then ln -sf "$ROOT/deploy/panel.sh" /usr/local/bin/direct-panel; ok cli_ok
else warn cli_other "$(dirname "$(dirname "$cur")")" "$ROOT"; fi
[ "$MODE" = repair ] || write_meta
summary
