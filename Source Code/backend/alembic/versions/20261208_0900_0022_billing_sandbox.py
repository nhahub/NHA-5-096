"""Add billing sandbox tables: payment_gateways, billing_payment_methods, billing_subscriptions, billing_invoices, billing_coupons.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-08 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "payment_gateways",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("provider", sa.Text(), nullable=False, unique=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False, server_default="sandbox"),
        sa.Column("is_authorized", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sandbox_account_label", sa.Text(), nullable=False, server_default=""),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("provider IN ('stripe', 'paypal')", name="ck_payment_gateways_provider"),
        sa.CheckConstraint("mode IN ('sandbox', 'live')", name="ck_payment_gateways_mode"),
    )

    op.execute(
        """
        INSERT INTO payment_gateways (provider, display_name, mode, is_authorized, sandbox_account_label)
        VALUES
          ('stripe', 'Stripe (Sandbox)', 'sandbox', true, 'acct_sandbox_nexus_stripe'),
          ('paypal', 'PayPal (Sandbox)', 'sandbox', false, 'sb-merchant@business.example.com')
        ON CONFLICT (provider) DO NOTHING;
        """
    )

    op.create_table(
        "billing_payment_methods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("gateway", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("brand", sa.Text(), nullable=False, server_default="Visa"),
        sa.Column("last4", sa.Text(), nullable=False, server_default="4242"),
        sa.Column("exp_month", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("exp_year", sa.Integer(), nullable=False, server_default="2028"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("gateway IN ('stripe', 'paypal')", name="ck_billing_payment_methods_gateway"),
    )
    op.create_index("ix_billing_payment_methods_tenant_id", "billing_payment_methods", ["tenant_id"])

    op.create_table(
        "billing_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("plan_slug", sa.Text(), nullable=False),
        sa.Column("plan_name", sa.Text(), nullable=False),
        sa.Column("amount_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("discount_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("coupon_code", sa.Text(), nullable=True),
        sa.Column("gateway", sa.Text(), nullable=False, server_default="stripe"),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("subscribed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column(
            "next_billing_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now() + interval '30 days'"),
        ),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("gateway IN ('stripe', 'paypal')", name="ck_billing_subscriptions_gateway"),
        sa.CheckConstraint("status IN ('active', 'cancelled', 'past_due')", name="ck_billing_subscriptions_status"),
    )

    op.create_table(
        "billing_invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invoice_number", sa.Text(), nullable=False, unique=True),
        sa.Column("plan_slug", sa.Text(), nullable=False),
        sa.Column("plan_name", sa.Text(), nullable=False),
        sa.Column("subtotal_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("discount_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("coupon_code", sa.Text(), nullable=True),
        sa.Column("total_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("gateway_fee_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("gateway", sa.Text(), nullable=False, server_default="stripe"),
        sa.Column("status", sa.Text(), nullable=False, server_default="paid"),
        sa.Column("external_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("gateway IN ('stripe', 'paypal')", name="ck_billing_invoices_gateway"),
        sa.CheckConstraint("status IN ('paid', 'open', 'void')", name="ck_billing_invoices_status"),
    )
    op.create_index("ix_billing_invoices_tenant_id", "billing_invoices", ["tenant_id"])

    op.create_table(
        "billing_coupons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("code", sa.Text(), nullable=False, unique=True),
        sa.Column("percent_off", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.execute(
        """
        INSERT INTO billing_coupons (code, percent_off, is_active)
        VALUES
          ('WELCOME20', 20, true),
          ('NEXUS10', 10, true)
        ON CONFLICT (code) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.drop_table("billing_coupons")
    op.drop_index("ix_billing_invoices_tenant_id", table_name="billing_invoices")
    op.drop_table("billing_invoices")
    op.drop_table("billing_subscriptions")
    op.drop_index("ix_billing_payment_methods_tenant_id", table_name="billing_payment_methods")
    op.drop_table("billing_payment_methods")
    op.drop_table("payment_gateways")
