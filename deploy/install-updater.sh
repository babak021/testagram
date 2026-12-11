#!/usr/bin/env bash
# Install (or with --remove, uninstall) the host-side updater as a systemd path unit. Idempotent.
#   bash deploy/install-updater.sh [--remove]
# The unit name is derived from the install folder, so two installs on one server never share an updater
# (the original /opt/direct keeps the name `direct-update`).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SLUG=$(basename "$ROOT" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9\n_-' '_' | sed 's/^[_-]*//')
UNIT=direct-update; [ "$(basename "$ROOT")" = direct ] || UNIT="direct-update-$SLUG"

if [ "${1:-}" = "--remove" ]; then
  systemctl disable --now "$UNIT.path" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$UNIT.path" "/etc/systemd/system/$UNIT.service"
  systemctl daemon-reload >/dev/null 2>&1 || true
  exit 0
fi

[ -d /run/systemd/system ] || { echo "systemd is not running here; the in-panel updater needs it" >&2; exit 1; }
command -v git >/dev/null && command -v rsync >/dev/null || { DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git rsync; }
install -d -m 700 "$ROOT/.update" "$ROOT/.update/work" "$ROOT/.update/backups"
install -d -m 755 "$ROOT/.update/ipc"
install -d -m 1777 "$ROOT/.update/ipc/inbox"
chmod +x "$ROOT/deploy/update.py"
cat > "/etc/systemd/system/$UNIT.service" <<EOF
[Unit]
Description=Direct panel updater ($ROOT)
[Service]
Type=oneshot
Environment=DIRECT_ROOT=$ROOT
ExecStart=/usr/bin/python3 $ROOT/deploy/update.py
TimeoutStartSec=3600
Nice=10
EOF
cat > "/etc/systemd/system/$UNIT.path" <<EOF
[Unit]
Description=Watch the panel's update requests ($ROOT)
[Path]
PathExistsGlob=$ROOT/.update/ipc/inbox/*.json
Unit=$UNIT.service
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now "$UNIT.path" >/dev/null
echo "updater installed: $UNIT.path $(systemctl is-active "$UNIT.path")"
