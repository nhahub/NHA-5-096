"""Expand channel check constraints to support Facebook, Instagram, X/Twitter, and Phone AI Calling.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-24 21:15:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_CHECK = "channel IN ('whatsapp', 'telegram', 'email')"
NEW_CHECK = "channel IN ('whatsapp', 'telegram', 'email', 'facebook', 'instagram', 'twitter', 'phone')"
TABLES = (
    ("channel_connections", "ck_channel_connections_channel_valid"),
    ("message_templates", "ck_message_templates_channel_valid"),
    ("conversations", "ck_conversations_channel_valid"),
    ("messages", "ck_messages_channel_valid"),
)


def upgrade() -> None:
    for table, constraint in TABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({NEW_CHECK})")


def downgrade() -> None:
    for table, constraint in TABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({OLD_CHECK})")
