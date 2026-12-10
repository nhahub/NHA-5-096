# Database

PostgreSQL 16, 35 tables, managed by 28 Alembic migrations (`Source Code/backend/alembic/versions`).

| File | What it is |
|---|---|
| `schema.sql` | Physical schema (tables, columns, types, keys, indexes, constraints) dumped with `pg_dump --schema-only` at migration `0028`. Structure only, no data. |
| `ERD-1-lead-generation-domain.png` | Tenant-scoped core: settings, ICP, agent runs and steps, leads, contacts, conversations, messages, CRM tables |
| `ERD-2-platform-support-billing.png` | Platform tables: users and memberships, support, moderation, billing, provider configuration |

Conventions: UUID primary keys, `created_at` / `updated_at` on every table, `tenant_id` foreign key and index on
every tenant-scoped table, enums stored as `text` with CHECK constraints, phone numbers in E.164, times in UTC.
The column-by-column description is in Section 4.2 and Appendix A of the project documentation, and the source of
truth for names is `Source Code/docs/CONTRACTS.md`.

Create the schema in an empty database:

```bash
psql -U app -d app -f schema.sql
# or, from Source Code/backend:  uv run poe migrate
```
