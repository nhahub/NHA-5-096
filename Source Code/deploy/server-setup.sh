#!/usr/bin/env bash
# Production server setup for CI/CD (idempotent; safe to re-run). Run on the server as `ubuntu`:
#   deploy/server-setup.sh
# - creates the host data folders used by docker-compose.prod.yml (${NEXUS_DATA_DIR}, default /var/lib/nexus)
# - installs and starts the auto-publish timer (deploy/autopublish.sh: deploys every CI-approved main commit)
# The app itself runs in Docker (restart: unless-stopped), so it comes back on its own after a reboot.
# A server still on the old host-process setup is switched over once with deploy/migrate-to-docker.sh.
set -Eeuo pipefail

app_dir="/var/www/html/Nexus-B2B"
cd "$app_dir"
data_dir="$(sed -nE 's/^NEXUS_DATA_DIR=(.+)$/\1/p' .env 2>/dev/null | tail -1)"
data_dir="${data_dir:-/var/lib/nexus}"

echo "== host data folders (${data_dir})"
sudo mkdir -p "${data_dir}"/{postgres,redis,uploads}
sudo chown 1001:1001 "${data_dir}/uploads"
id -nG | grep -qw docker || echo "WARNING: $(whoami) is not in the docker group"

echo "== firewall: containers -> WAHA"
deploy/allow-waha-from-docker.sh

echo "== auto-publish timer"
for unit in deploy/systemd/*.service deploy/systemd/*.timer; do
  sudo install -m 644 "$unit" "/etc/systemd/system/$(basename "$unit")"
  echo "installed $(basename "$unit")"
done
sudo systemctl daemon-reload
sudo systemctl enable --now nexus-autopublish.timer >/dev/null
echo "auto-publish timer: $(systemctl is-active nexus-autopublish.timer)"
echo "done. Status: docker compose -f docker-compose.prod.yml ps ; logs: journalctl -u nexus-autopublish -f"
