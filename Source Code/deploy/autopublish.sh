#!/usr/bin/env bash
# Auto-publish: keeps the server on the latest `main` commit that passed CI. Runs ON THE SERVER.
#
# Started every minute by the systemd timer nexus-autopublish.timer (deploy/systemd/). Each run:
#   1. reads the newest commit on origin/main (git ls-remote, read-only deploy key)
#   2. does nothing if the server already runs it, or if publishing it failed before
#   3. asks GitHub whether the "CI gate" check passed on that commit:
#        still running -> try again next minute;  failed -> never publish it;  passed -> deploy/deploy.sh <sha>
# deploy/deploy.sh does the build/restart/health-check and rolls back by itself on failure.
#
# Manual run:  deploy/autopublish.sh        Logs:  journalctl -u nexus-autopublish  and  ~/nexus-deploy.log
set -Eeuo pipefail

main() {
  local app_dir="/var/www/html/Nexus-B2B"
  local branch="main"
  local check_name="CI gate"
  local state_dir="${HOME}/.local/state/nexus-autopublish"
  export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
  export GIT_TERMINAL_PROMPT=0

  log() { printf '[autopublish] %s\n' "$*"; }
  mkdir -p "$state_dir"
  cd "$app_dir"

  local remote_url repo
  remote_url="$(git remote get-url origin)"
  repo="$(sed -E 's#^(git@github\.com:|https://github\.com/)##; s#\.git$##' <<<"$remote_url")"

  local sha current
  sha="$(git ls-remote origin "refs/heads/${branch}" | cut -f1)"
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { log "could not read origin/${branch}"; exit 1; }
  current="$(git rev-parse HEAD)"
  [[ "$sha" == "$current" ]] && exit 0 # up to date: stay quiet

  if [[ -f "${state_dir}/rejected" ]] && grep -qx "$sha" "${state_dir}/rejected"; then
    exit 0 # already decided not to publish this commit; wait for the next one
  fi

  # Ask GitHub for the "CI gate" check run on this commit (public repo: no token needed).
  local api="https://api.github.com/repos/${repo}/commits/${sha}/check-runs?check_name=${check_name// /%20}&filter=latest"
  local auth=()
  [[ -n "${GITHUB_TOKEN:-}" ]] && auth=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
  local body verdict
  body="$(curl -fsS -m 20 -H "Accept: application/vnd.github+json" "${auth[@]}" "$api")" || {
    log "GitHub API unreachable or rate-limited; will retry"
    exit 0
  }
  verdict="$(python3 -c '
import json, sys
runs = json.load(sys.stdin).get("check_runs", [])
if not runs:
    print("missing")
elif any(r["status"] != "completed" for r in runs):
    print("pending")
elif all(r["conclusion"] == "success" for r in runs):
    print("success")
else:
    print("failure")
' <<<"$body")"

  case "$verdict" in
    pending | missing)
      log "${sha:0:7}: CI gate ${verdict}; waiting"
      exit 0
      ;;
    failure)
      log "${sha:0:7}: CI gate FAILED on main; not publishing it"
      echo "$sha" >> "${state_dir}/rejected"
      exit 0
      ;;
  esac

  log "${sha:0:7}: CI gate passed; publishing (server was on ${current:0:7})"
  local rc=0
  "${app_dir}/deploy/deploy.sh" "$sha" || rc=$?
  case "$rc" in
    0) log "${sha:0:7}: published" ;;
    2) log "${sha:0:7}: deploy refused before changing anything; will retry (see ~/nexus-deploy.log)" ;;
    *)
      log "${sha:0:7}: deploy failed and was rolled back; it will not be retried (see ~/nexus-deploy.log)"
      echo "$sha" >> "${state_dir}/rejected"
      exit 1
      ;;
  esac
}

main "$@"
