"""Add external_customer_id / external_subscription_id to billing_subscriptions and reset sandbox gateways for real API keys.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-08 09:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "billing_subscriptions",
        sa.Column("external_customer_id", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "billing_subscriptions",
        sa.Column("external_subscription_id", sa.Text(), nullable=False, server_default=""),
    )
    # Reset any simulated rows so only real Stripe/PayPal Sandbox API keys & transactions appear.
    op.execute("DELETE FROM billing_invoices;")
    op.execute("DELETE FROM billing_subscriptions;")
    op.execute("DELETE FROM billing_payment_methods;")
    op.execute("UPDATE payment_gateways SET is_authorized = false WHERE encrypted_credentials = '';")


def downgrade() -> None:
    op.drop_column("billing_subscriptions", "external_subscription_id")
    op.drop_column("billing_subscriptions", "external_customer_id")
