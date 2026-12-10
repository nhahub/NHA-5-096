#!/usr/bin/env bash
# ONE-TIME switch of the production server from host processes (systemd + `docker compose` db/redis with
# Docker-managed volumes) to the Docker stack in docker-compose.prod.yml, with all data on the host disk.
#
#   deploy/migrate-to-docker.sh            (run on the server as `ubuntu`, from the repo root, on `main`)
#
# 1. builds the images while the old app keeps serving (short downtime)
# 2. adds POSTGRES_USER/PASSWORD/DB to .env from the current DATABASE_URL if they are missing
# 3. stops the old app (systemd units) and the old db/redis containers (kept, not deleted: they are the backup)
# 4. copies the data to ${NEXUS_DATA_DIR} (default /var/lib/nexus): postgres/, redis/, uploads/
# 5. starts the stack and health-checks it
# If step 5 fails, everything is switched back to the old setup automatically. The old Docker volumes and
# backend/data/uploads are never modified or deleted.
set -Eeuo pipefail

app_dir="/var/www/html/Nexus-B2B"
compose_file="docker-compose.prod.yml"
old_db="nexus-b2b-db-1"
old_redis="nexus-b2b-redis-1"
old_pg_volume="nexus-b2b_pgdata"
old_redis_volume="nexus-b2b_redisdata"
old_units=(nexus-api nexus-worker nexus-frontend)
state_dir="${HOME}/.local/state/nexus-deploy"

log() { printf '[migrate %s] %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }

cd "$app_dir"
export COMPOSE_PROJECT_NAME=nexus
[[ -f "$compose_file" ]] || die "$compose_file not found: check out a main commit that contains it first"
[[ -f .env ]] || die ".env not found"

data_dir="$(sed -nE 's/^NEXUS_DATA_DIR=(.+)$/\1/p' .env | tail -1)"
data_dir="${data_dir:-/var/lib/nexus}"
[[ -f "${data_dir}/.docker-stack" ]] && die "already migrated (${data_dir}/.docker-stack exists)"

# --- 2. database credentials for the containers (taken from the current DATABASE_URL, never printed)
if ! grep -q '^POSTGRES_PASSWORD=' .env; then
  url="$(sed -nE 's/^DATABASE_URL=(.+)$/\1/p' .env | tail -1)"
  [[ "$url" =~ ^[a-z+]+://([^:]+):([^@]+)@[^/]+/([^?]+) ]] || die "cannot parse DATABASE_URL in .env"
  {
    echo ""
    echo "# --- Production Docker stack (added by deploy/migrate-to-docker.sh)"
    echo "POSTGRES_USER=${BASH_REMATCH[1]}"
    echo "POSTGRES_PASSWORD=${BASH_REMATCH[2]}"
    echo "POSTGRES_DB=${BASH_REMATCH[3]}"
    echo "NEXUS_DATA_DIR=${data_dir}"
  } >> .env
  log "added POSTGRES_USER/POSTGRES_PASSWORD/POSTGRES_DB/NEXUS_DATA_DIR to .env"
fi

sudo systemctl stop nexus-autopublish.timer 2>/dev/null || true
trap 'sudo systemctl start nexus-autopublish.timer 2>/dev/null || true' EXIT

"$app_dir/deploy/allow-waha-from-docker.sh"

# --- 1. build while the old app is still serving
tag="$(git rev-parse --short=12 HEAD)"
log "building images (tag ${tag}); the old app keeps running meanwhile"
IMAGE_TAG="$tag" docker compose -f "$compose_file" build

switch_back() {
  log "!!! the Docker stack did not come up healthy - switching back to the old setup"
  IMAGE_TAG="$tag" docker compose -f "$compose_file" down --remove-orphans || true
  rm -f "${data_dir}/.docker-stack"
  docker update --restart unless-stopped "$old_db" "$old_redis" >/dev/null || true
  docker start "$old_db" "$old_redis" >/dev/null || true
  sleep 5
  sudo systemctl enable --now "${old_units[@]}" || true
  log "old setup restarted; data in ${data_dir} left for inspection"
  exit 1
}

# --- 3. stop the old app and the old containers (kept as backup)
log "stopping the old app and the old db/redis containers (downtime starts)"
sudo systemctl stop "${old_units[@]}" || true
docker update --restart no "$old_db" "$old_redis" >/dev/null 2>&1 || true
docker stop "$old_db" "$old_redis" >/dev/null 2>&1 || true

# --- 4. copy the data onto the host disk (originals untouched)
sudo mkdir -p "${data_dir}"/{postgres,redis,uploads}
copy_volume() { # $1 volume  $2 target dir
  if [[ -n "$(sudo ls -A "$2")" ]]; then
    log "$2 is not empty; keeping it as is"
  elif docker volume inspect "$1" >/dev/null 2>&1; then
    docker run --rm -v "$1":/from:ro -v "$2":/to alpine:3 sh -c 'cp -a /from/. /to/'
    log "copied volume $1 -> $2"
  else
    log "volume $1 not found; $2 starts empty"
  fi
}
copy_volume "$old_pg_volume" "${data_dir}/postgres"
copy_volume "$old_redis_volume" "${data_dir}/redis"
if [[ -d backend/data/uploads ]]; then
  sudo rsync -a backend/data/uploads/ "${data_dir}/uploads/"
  log "copied backend/data/uploads -> ${data_dir}/uploads"
fi
sudo chown -R 1001:1001 "${data_dir}/uploads"
sudo touch "${data_dir}/.docker-stack"

# --- 5. start the stack
trap 'switch_back' ERR
log "starting the Docker stack"
IMAGE_TAG="$tag" docker compose -f "$compose_file" up -d --wait --wait-timeout 120 db redis
IMAGE_TAG="$tag" docker compose -f "$compose_file" run --rm --no-deps api alembic upgrade head
IMAGE_TAG="$tag" docker compose -f "$compose_file" up -d --remove-orphans --wait --wait-timeout 180
for url in http://127.0.0.1:8000/health http://127.0.0.1:3001/ http://127.0.0.1:3001/api/v1/health; do
  for i in $(seq 1 30); do curl -fsS -o /dev/null -m 5 "$url" && break; [[ $i == 30 ]] && false; sleep 2; done
  log "healthy: $url"
done
trap - ERR

mkdir -p "$state_dir"
echo "$tag" > "${state_dir}/current_tag"
sudo systemctl disable "${old_units[@]}" >/dev/null 2>&1 || true
log "=== migrated: the app now runs in Docker; data is in ${data_dir} ==="
log "old backups kept: Docker volumes ${old_pg_volume} / ${old_redis_volume}, containers ${old_db} / ${old_redis}, backend/data/uploads"
