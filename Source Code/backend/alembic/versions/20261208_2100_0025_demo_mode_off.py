"""Demo mode off: messages go to the leads' real numbers.

Every existing workspace gets demo_mode = false, and new workspaces start with it off. Demo routing still exists
for a workspace that switches it on (the seed-demo tenant does), but nothing turns it on by default any more.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-08 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("business_settings", "demo_mode", server_default=sa.text("false"))
    op.execute("UPDATE business_settings SET demo_mode = false WHERE demo_mode")


def downgrade() -> None:
    op.alter_column("business_settings", "demo_mode", server_default=sa.text("true"))
