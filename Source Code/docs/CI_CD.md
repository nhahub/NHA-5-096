# CI/CD

```
feature/xyz ──PR──▶ develop ──PR──▶ main ──────────────▶ production server
               ▲                ▲          auto-publish (every minute):
          "CI gate"     "CI gate" +      newest main commit whose "CI gate" passed
          must pass     "Branch policy"  is deployed, health-checked, rolled back on failure
```

## Branch rules

| Branch | Direct push | Merged by | Required checks |
| --- | --- | --- | --- |
| `main` | blocked | pull request **from `develop` only** (merge commit), 1 approval | `CI gate`, `Branch policy` |
| `develop` | blocked | pull request from any work branch (squash or merge), 1 approval; branch must be up to date with `develop` | `CI gate` |

On both branches:
- Force-pushes and deleting the branch are blocked.
- An approval must come from someone other than the last person who pushed, and pushing new commits dismisses it.
- Review conversations must be resolved before merging.
- Changes to `.github/`, `deploy/`, `CLAUDE.md`, `docs/CONTRACTS.md` or this file need a **code-owner** approval
  (`.github/CODEOWNERS`). Without this, a PR could edit `ci.yml` to skip the gates and still get a green check.

GitHub enforces these rules with **rulesets** (`.github/rulesets/*.json`), and the rules apply to admins as well.
The short version for contributors is in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Daily workflow (on your own machine)

```bash
git switch develop && git pull
git switch -c feature/short-name          # always branch off develop
# ... work, commit ...
git push -u origin feature/short-name
```

1. Open a pull request **into `develop`**. The CI gates run, and the PR can be merged only once `CI gate` is green, a
   teammate has approved, and the branch is up to date with `develop` (use "Update branch" if GitHub asks).
2. To release, open a pull request **from `develop` into `main`**. `CI gate` and `Branch policy` must pass, and a
   teammate must approve. Use
   **"Create a merge commit"** so `main` and `develop` keep the same history.
3. The merge into `main` runs CI again on `main`. Once it passes, the server publishes the commit within about a minute.

Before opening a PR, run the main checks locally: `cd backend && uv run poe check`, `cd frontend && npm run check`, and
`python .github/scripts/arch_guard.py`.

## The CI gates (`.github/workflows/ci.yml`)

`CI gate` passes only when **every** job below passed.

| Job | What must be true |
| --- | --- |
| Backend | `uv.lock` is up to date; ruff lint and format; mypy; Alembic has a single head; migrations apply to an empty DB, match the models (`alembic check`), roll back to base and re-apply; pytest passes (mock adapters and mock LLM); line coverage is at least **70%** (`COVERAGE_MIN`) |
| Frontend | `npm ci` (lockfile up to date); eslint; TypeScript; vitest; `next build`; `npm audit` finds no high or critical vulnerabilities |
| Security | gitleaks finds no secrets anywhere in the git history; `pip-audit` finds no known vulnerabilities in Python deps; on PRs, dependency review blocks any **new** dependency with a high-severity advisory |
| Architecture | `.github/scripts/arch_guard.py` enforces the CLAUDE.md rules: no LLM SDK imports outside `app/adapters/llm`, no direct `lead.status =`, and no **new** concrete-adapter imports in business code (the existing ones are listed in `R4_KNOWN`) |
| Smoke test | the whole app boots: API `/api/v1/health` reports db and redis `ok`, the worker stays up, and the frontend serves `/` and proxies `/api/v1/health` |
| Docker | the three production images build; the full `docker-compose.prod.yml` stack starts healthy; data is on the host disk and survives recreating the containers ([DOCKER.md](DOCKER.md)) |

When a gate fails, the job log shows which step failed and why. Fix it on your branch and push; the checks re-run on
their own.

## Publishing to the server (`deploy/autopublish.sh` + `deploy/deploy.sh`)

The server pulls; GitHub never connects to it, so no secrets or open ports are needed. Every minute the systemd timer
`nexus-autopublish.timer` runs `deploy/autopublish.sh`, which:

1. reads the newest commit on `origin/main`, and does nothing if the server already runs it;
2. asks GitHub for that commit's `CI gate` result. While it's **pending** it waits; if it **failed**, that commit
   is never published; if it **passed**, it calls `deploy/deploy.sh <sha>`.

`deploy/deploy.sh`:

1. refuses to run if the server checkout has edited tracked files, and takes a lock so only one deploy runs at a time;
2. checks out the commit on `main` and builds the Docker images (`nexus-backend`, `nexus-frontend`, `nexus-db`) tagged
   with the commit;
3. starts `db` and `redis`, runs `alembic upgrade head`, starts `api`, `worker` and `web`, then health-checks
   `:8000/health` and `:3001` (see [DOCKER.md](DOCKER.md); data stays in `/var/lib/nexus` on the host);
4. **if anything fails it rolls back**: it starts the previous release's images again (kept on the server, so no
   rebuild) and checks out the previous commit. That commit is not
   retried; push a fix instead. Database migrations are not rolled back, so keep migrations backward compatible.

| Task | Command (on the server) |
| --- | --- |
| Watch the publisher | `journalctl -u nexus-autopublish -f` |
| Deploy log | `tail -f ~/nexus-deploy.log` |
| Timer status | `systemctl list-timers nexus-autopublish.timer` |
| Pause / resume auto-publish | `sudo systemctl stop nexus-autopublish.timer` / `sudo systemctl start nexus-autopublish.timer` |
| Publish now | `sudo systemctl start nexus-autopublish.service` |
| Retry a commit that failed to deploy | remove its line from `~/.local/state/nexus-autopublish/rejected` |
| Redeploy the current commit | `deploy/deploy.sh` |

Never edit files in the server checkout. Changes reach the server only through `main`.

## One-time setup

### On the server

```bash
cd /var/www/html/Nexus-B2B && deploy/server-setup.sh
```

This creates the host data folders (`/var/lib/nexus`), allows the stack's subnet to reach WAHA through the firewall,
and starts the auto-publish timer. A server still on the old host-process setup is switched once with
`deploy/migrate-to-docker.sh` ([DOCKER.md](DOCKER.md)).

### On GitHub (repo **Settings**)

1. **Rules → Rulesets → New ruleset → Import a ruleset.** Import `.github/rulesets/develop.json`, then
   `.github/rulesets/main.json`. If you imported an older version, delete it first, or edit it to match.
   Everyone listed in `.github/CODEOWNERS` must have write access (Settings → Collaborators).
2. **General → Pull Requests:** keep "Allow merge commits" enabled, because `develop → main` needs it.
3. **Deploy keys:** the server's key (`~/.ssh/id_ed25519`) only needs **read** access. Turn off "Allow write access".

To apply the rulesets with the GitHub CLI instead of the UI, run this from a machine logged in as a repo admin:

```bash
gh api -X POST repos/MoamenTalaat04/Nexus-B2B/rulesets --input .github/rulesets/develop.json
gh api -X POST repos/MoamenTalaat04/Nexus-B2B/rulesets --input .github/rulesets/main.json
```
