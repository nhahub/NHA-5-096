"""contacts.on_whatsapp (whether WhatsApp can deliver to a mobile) and contact source 'web_search'.

null = unknown, false = WhatsApp reported the number undeliverable (error 131026: not on WhatsApp, or it blocked
the business), true = a message to it was delivered. Sending skips mobiles marked false.

contacts.source gains 'web_search': numbers the agent found in Google's results for the business (find-phones).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-03 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


OLD_SOURCES = "source IN ('google_places', 'website', 'manual', 'lead_initiated')"
NEW_SOURCES = "source IN ('google_places', 'website', 'web_search', 'manual', 'lead_initiated')"


def upgrade() -> None:
    op.add_column("contacts", sa.Column("on_whatsapp", sa.Boolean(), nullable=True))
    op.drop_constraint(op.f("ck_contacts_source_valid"), "contacts", type_="check")
    op.create_check_constraint(op.f("ck_contacts_source_valid"), "contacts", NEW_SOURCES)


def downgrade() -> None:
    op.execute("UPDATE contacts SET source = 'website' WHERE source = 'web_search'")
    op.drop_constraint(op.f("ck_contacts_source_valid"), "contacts", type_="check")
    op.create_check_constraint(op.f("ck_contacts_source_valid"), "contacts", OLD_SOURCES)
    op.drop_column("contacts", "on_whatsapp")
