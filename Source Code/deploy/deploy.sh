#!/usr/bin/env bash
# Production deploy for NEXUS B2B (Docker). Runs ON THE SERVER.
#
#   deploy/deploy.sh [<commit-sha>]      (default: latest origin/main)
# Normally started by deploy/autopublish.sh (systemd timer) for every main commit whose "CI gate" passed.
#
# Steps: fetch -> check out the commit on `main` -> build images tagged with the commit -> start db + redis
#        -> run Alembic migrations -> start api, worker, web, voice-bridge -> health checks.
# If anything after the checkout fails, the previous release's images are started again (no rebuild) and the
# code is checked out back. Database migrations are NOT rolled back.
# Data never lives in the containers: see docker-compose.prod.yml (${NEXUS_DATA_DIR}, default /var/lib/nexus).
#
# Exit codes: 0 deployed | 1 failed (rolled back) | 2 refused before changing anything.
#
# Everything is inside main() so bash parses the whole file before running it: the checkout below
# replaces this very file.
set -Eeuo pipefail

main() {
  local app_dir="/var/www/html/Nexus-B2B"
  local branch="main"
  local compose_file="docker-compose.prod.yml"
  local api_health="http://127.0.0.1:8000/health"
  local web_health="http://127.0.0.1:3001/"
  local log_file="${HOME}/nexus-deploy.log"
  local state_dir="${HOME}/.local/state/nexus-deploy"

  export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
  export GIT_TERMINAL_PROMPT=0
  export COMPOSE_PROJECT_NAME=nexus

  exec > >(tee -a "$log_file") 2>&1
  log() { printf '[deploy %s] %s\n' "$(date -u +%FT%TZ)" "$*"; }
  die() { log "ERROR: $*"; exit 1; }
  # Refused before anything was changed (exit 2): the caller may simply try again later.
  refuse() { log "REFUSED (nothing changed): $*"; exit 2; }

  # Accept only "deploy <sha>" / "<sha>" / nothing.
  local request="${SSH_ORIGINAL_COMMAND:-${1:-}}"
  request="${request#deploy}"
  request="${request//[[:space:]]/}"
  if [[ -n "$request" && ! "$request" =~ ^[0-9a-f]{7,40}$ ]]; then
    refuse "invalid request; expected: deploy <commit-sha>"
  fi

  # One deploy at a time.
  exec 9>/tmp/nexus-deploy.lock
  flock -w 600 9 || refuse "another deploy is still running"

  cd "$app_dir"
  mkdir -p "$state_dir"
  log "=== deploy requested: ${request:-latest origin/$branch} ==="

  local data_dir
  data_dir="$(sed -nE 's/^NEXUS_DATA_DIR=(.+)$/\1/p' .env 2>/dev/null | tail -1)"
  data_dir="${data_dir:-/var/lib/nexus}"
  [[ -f "${data_dir}/.docker-stack" ]] ||
    refuse "this server is not on the Docker stack yet; run deploy/migrate-to-docker.sh once"

  if ! git diff --quiet || ! git diff --cached --quiet; then
    git status --short
    refuse "the server checkout has local changes to tracked files; not overwriting them"
  fi

  git fetch --prune origin "$branch"
  local target
  target="$(git rev-parse --verify "${request:-origin/$branch}^{commit}")" || die "unknown commit: $request"
  git merge-base --is-ancestor "$target" "origin/$branch" || die "$target is not on origin/$branch"

  local previous previous_tag tag
  previous="$(git rev-parse HEAD)"
  previous_tag="$(cat "${state_dir}/current_tag" 2>/dev/null || true)"
  tag="${target:0:12}"

  dc() { docker compose -f "$compose_file" "$@"; }

  wait_healthy() {
    local url
    for url in "$api_health" "$web_health"; do
      local ok=""
      for _ in $(seq 1 45); do
        if curl -fsS -o /dev/null -m 5 "$url"; then ok=1; break; fi
        sleep 2
      done
      [[ -n "$ok" ]] || { log "health check failed: $url"; return 1; }
      log "healthy: $url"
    done
    local svc
    for svc in db redis api worker web voice-bridge; do
      [[ "$(docker inspect -f '{{.State.Running}}' "nexus-${svc}-1" 2>/dev/null)" == "true" ]] ||
        { log "container not running: nexus-${svc}-1"; return 1; }
    done
  }

  start_release() { # $1 = image tag
    IMAGE_TAG="$1" dc up -d --remove-orphans --wait --wait-timeout 180
  }

  rollback() {
    trap - ERR
    log "!!! deploy of $target failed - rolling back to $previous (images: ${previous_tag:-none})"
    git checkout --force -B "$branch" "$previous"
    if [[ -n "$previous_tag" ]] && docker image inspect "nexus-backend:${previous_tag}" >/dev/null 2>&1; then
      start_release "$previous_tag" || true
    else
      log "previous images not found; rebuilding $previous"
      IMAGE_TAG="${previous:0:12}" dc build && start_release "${previous:0:12}" || true
    fi
    if wait_healthy; then
      log "rolled back to $previous (database migrations, if any, were kept)"
    else
      log "ROLLBACK ALSO FAILED - manual attention needed (docker compose -f $compose_file ps)"
    fi
    exit 1
  }
  trap rollback ERR

  log "checking out $target (was $previous)"
  git checkout -B "$branch" "$target"
  git branch --set-upstream-to="origin/$branch" "$branch" >/dev/null

  log "building images nexus-{backend,frontend,db,voice-bridge}:${tag}"
  IMAGE_TAG="$tag" dc build

  log "starting db + redis"
  IMAGE_TAG="$tag" dc up -d --wait --wait-timeout 120 db redis

  log "running migrations"
  IMAGE_TAG="$tag" dc run --rm --no-deps api alembic upgrade head

  log "starting api, worker, web"
  start_release "$tag"
  wait_healthy || false

  trap - ERR
  echo "$tag" > "${state_dir}/current_tag"

  # Keep this release's and the previous release's images (for instant rollback); drop older ones.
  local keep="${tag}|${previous_tag:-none}"
  docker images --format '{{.Repository}}:{{.Tag}}' |
    grep -E '^nexus-(backend|frontend|db|voice-bridge):' | grep -vE ":(${keep}|latest)$" |
    xargs -r docker rmi >/dev/null 2>&1 || true
  docker image prune -f >/dev/null 2>&1 || true

  log "=== deployed $(git log -1 --format='%h %s') ==="
}

main "$@"
