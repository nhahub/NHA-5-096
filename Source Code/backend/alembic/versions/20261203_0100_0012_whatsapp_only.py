"""WhatsApp is the only messaging channel; Telegram (lead channel and owner alerts) is removed.

- Deletes channel rows that are not WhatsApp (connections, templates, conversations, messages).
- Narrows the channel CHECK constraints back to ('whatsapp').
- Drops business_settings.telegram_chat_id / telegram_link_code and notifications.telegram_sent_at.

Downgrade restores the columns and the wider constraints, but not the deleted rows.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03 01:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_CHECK = "channel IN ('whatsapp')"
OLD_CHECK = "channel IN ('whatsapp', 'telegram', 'email', 'facebook', 'instagram', 'twitter', 'phone')"
# Children first, so deleting never trips a foreign key.
TABLES = (
    ("messages", "ck_messages_channel_valid"),
    ("conversations", "ck_conversations_channel_valid"),
    ("message_templates", "ck_message_templates_channel_valid"),
    ("channel_connections", "ck_channel_connections_channel_valid"),
)


def upgrade() -> None:
    for table, constraint in TABLES:
        op.execute(f"DELETE FROM {table} WHERE channel <> 'whatsapp'")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({NEW_CHECK})")
    op.drop_column("business_settings", "telegram_link_code")
    op.drop_column("business_settings", "telegram_chat_id")
    op.drop_column("notifications", "telegram_sent_at")


def downgrade() -> None:
    op.add_column("notifications", sa.Column("telegram_sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("business_settings", sa.Column("telegram_chat_id", sa.Text(), nullable=True))
    op.add_column("business_settings", sa.Column("telegram_link_code", sa.Text(), nullable=True))
    for table, constraint in TABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({OLD_CHECK})")
