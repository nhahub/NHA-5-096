"""Leads can be deleted by the owner: leads.deleted_at (soft delete).

A deleted lead keeps its row, history, opt-out and dedupe_key, so sourcing never re-adds the same business and an
opted-out lead can never be messaged again. Every list, count, detail and agent job filters `deleted_at IS NULL`.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-03 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("leads", "deleted_at")
