"""abuse_flags.source: add 'support_chat' (prompt injection typed into the AI Support Assistant).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-08 23:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_abuse_flags_source_valid"


def upgrade() -> None:
    op.execute(f"ALTER TABLE abuse_flags DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(
        f"ALTER TABLE abuse_flags ADD CONSTRAINT {NAME} "
        "CHECK (source IN ('lead_create', 'simulated_reply', 'support_chat'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM abuse_flags WHERE source = 'support_chat'")
    op.execute(f"ALTER TABLE abuse_flags DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(f"ALTER TABLE abuse_flags ADD CONSTRAINT {NAME} CHECK (source IN ('lead_create', 'simulated_reply'))")
