"""Add whatsapp_voice channel type to channel CHECK constraints.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-08 12:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_CHECK = "channel IN ('whatsapp', 'whatsapp_voice')"
OLD_CHECK = "channel IN ('whatsapp')"
TABLES = (
    ("messages", "ck_messages_channel_valid"),
    ("conversations", "ck_conversations_channel_valid"),
    ("message_templates", "ck_message_templates_channel_valid"),
    ("channel_connections", "ck_channel_connections_channel_valid"),
)


def upgrade() -> None:
    for table, constraint in TABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({NEW_CHECK})")


def downgrade() -> None:
    for table, constraint in TABLES:
        op.execute(f"DELETE FROM {table} WHERE channel <> 'whatsapp'")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({OLD_CHECK})")
