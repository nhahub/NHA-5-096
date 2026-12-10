# Docker (production)

Production runs as a Docker Compose stack (`docker-compose.prod.yml`). Local development is unchanged: it still
uses `docker-compose.yml` for Postgres and Redis only, and runs the app with `uv` / `npm` (see the README).

## Images

| Image | Built from | Runs as | Containers |
| --- | --- | --- | --- |
| `nexus-backend:<commit>` | `backend/Dockerfile` (Python 3.12, `uv sync --locked --no-dev`) | uid 1001 | `api` (uvicorn, :8000) and `worker` (arq) |
| `nexus-frontend:<commit>` | `frontend/Dockerfile` (Node 22, Next.js standalone) | `node` | `web` (:3001) |
| `nexus-db:<commit>` | `database/Dockerfile` (PostgreSQL 16.16) | `postgres` | `db` (:5432) |
| `redis:7` (official) | – | `redis` | `redis` (:6379, append-only file on) |

Each deploy tags the images with the commit, and the previous release's images are kept for instant rollback.

## Data stays on the server's disk

No data lives inside a container, an image, or a Docker-managed volume. Everything persistent is a **bind mount**
under `NEXUS_DATA_DIR` (default `/var/lib/nexus`):

| Host folder | Mounted at | Contents |
| --- | --- | --- |
| `/var/lib/nexus/postgres` | `db:/var/lib/postgresql/data` | the whole PostgreSQL data directory |
| `/var/lib/nexus/redis` | `redis:/data` | Redis append-only file (job queue) |
| `/var/lib/nexus/uploads` | `api`/`worker:/app/data/uploads` | files tenants upload (owned by uid 1001) |

Rebuilding, removing or upgrading containers never touches these folders. CI proves this on every PR: the
`Docker` job writes a row, recreates the containers, and checks that the row is still there.
**Back up `/var/lib/nexus`** (for example a nightly `pg_dump` plus a copy of `uploads/`). It is the only
place the data exists.

## Networking

- Every port is published on `127.0.0.1` only. nginx is the public entry point and proxies `nexusb2b.app` to `:3001`.
  The frontend proxies `/api/*` to the `api` container.
- The stack's network uses a fixed subnet (`NEXUS_SUBNET`, default `172.31.250.0/24`). WAHA runs on the host network,
  and the host firewall rejects inbound traffic except 22/80/443, so `deploy/allow-waha-from-docker.sh` allows
  exactly that subnet to reach port 3005. Containers reach WAHA at `http://host.docker.internal:3005`.

## Configuration

The stack reads the repo-root `.env` (the same file as before). The Docker-only settings are documented in
`.env.example`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `NEXUS_DATA_DIR`, `WAHA_DOCKER_URL`, `NEXUS_SUBNET`.
Inside the containers, `DATABASE_URL`, `REDIS_URL`, `WAHA_BASE_URL` and `UPLOAD_DIR` are set by the compose file.

## Everyday commands (on the server, in `/var/www/html/Nexus-B2B`)

| Task | Command |
| --- | --- |
| Status | `docker compose -f docker-compose.prod.yml ps` |
| Logs | `docker compose -f docker-compose.prod.yml logs -f api` (or `worker`, `web`, `db`) |
| Restart one service | `docker compose -f docker-compose.prod.yml restart worker` |
| psql | `docker compose -f docker-compose.prod.yml exec db psql -U app app` |
| Deploy | automatic (see [CI_CD.md](CI_CD.md)); by hand: `deploy/deploy.sh` |

Don't run `docker compose -f docker-compose.prod.yml up --build` by hand. Deploys go through `deploy/deploy.sh`,
which tags images, runs migrations, health-checks, and rolls back on failure.

## One-time switch from the old setup

A server that still runs the app as host processes (systemd units, plus the dev `docker-compose.yml` with
Docker-managed volumes) is switched once, on `main`, with:

```bash
deploy/migrate-to-docker.sh
```

The script:
1. builds the images while the old app keeps serving;
2. adds the `POSTGRES_*` settings to `.env` (taken from `DATABASE_URL`);
3. stops the old app and the old db/redis containers;
4. copies the Postgres volume, Redis volume and `backend/data/uploads` into `/var/lib/nexus`;
5. starts the stack and health-checks it.

If the new stack isn't healthy, it switches back to the old setup automatically. The old volumes, containers and
upload folder are kept untouched as a backup. Until this has run, `deploy/deploy.sh` refuses (exit 2), so
auto-publish just waits.
