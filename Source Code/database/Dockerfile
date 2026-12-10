# syntax=docker/dockerfile:1
# NEXUS database image: PostgreSQL 16 (pinned to the version the existing data was created with).
# The data directory is NOT inside the image or a Docker volume: docker-compose.prod.yml mounts it from the
# server's disk (${NEXUS_DATA_DIR}/postgres), so data survives rebuilding, removing or upgrading the container.
FROM postgres:16.16

# The schema itself comes from Alembic migrations (run by the deploy). This only prepares a brand-new data dir.
COPY initdb/ /docker-entrypoint-initdb.d/

HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=20 \
  CMD pg_isready -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-postgres}" || exit 1
