"""Add users.last_login_at and db_backups table for admin insights & backup tracking.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-08 00:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "db_backups",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="completed"),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("server_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("drive_synced", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("drive_folder_name", sa.Text(), nullable=False, server_default="NEXUS-Backups"),
        sa.Column("issue_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('completed', 'failed', 'issue_flagged')", name="ck_db_backups_status"),
    )


def downgrade() -> None:
    op.drop_table("db_backups")
    op.drop_column("users", "last_login_at")
