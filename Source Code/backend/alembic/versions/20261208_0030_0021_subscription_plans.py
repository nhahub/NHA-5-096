"""Add subscription_plans table and tenants.plan_slug for Super Admin pricing & discounts.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-08 00:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("plan_slug", sa.Text(), nullable=False, server_default="whatsapp-text-workspace"),
    )

    op.create_table(
        "subscription_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False, server_default="whatsapp"),
        sa.Column("scope", sa.Text(), nullable=False, server_default="per_workspace"),
        sa.Column("agent_mode", sa.Text(), nullable=False, server_default="text_only"),
        sa.Column("price_usd", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("discount_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("contact_sales", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
        sa.CheckConstraint("category IN ('whatsapp', 'omnichannel', 'telegram')", name="ck_subscription_plans_category"),
        sa.CheckConstraint("scope IN ('per_workspace', 'all_workspaces')", name="ck_subscription_plans_scope"),
        sa.CheckConstraint("agent_mode IN ('text_only', 'text_voice')", name="ck_subscription_plans_agent_mode"),
        sa.CheckConstraint("discount_percent >= 0 AND discount_percent <= 90", name="ck_subscription_plans_discount"),
    )

    op.execute(
        """
        INSERT INTO subscription_plans (slug, name, category, scope, agent_mode, price_usd, discount_percent, contact_sales, description, features, is_active, sort_order)
        VALUES
        (
            'whatsapp-text-workspace',
            'WhatsApp Text Agent',
            'whatsapp',
            'per_workspace',
            'text_only',
            49.00,
            0,
            false,
            'AI-powered WhatsApp text outreach, lead qualification, and reply automation for a single workspace.',
            '["Single business workspace", "AI Text Outreach & Reply Agent", "Lead discovery & phone enrichment", "Built-in CRM pipeline & analytics"]'::jsonb,
            true,
            1
        ),
        (
            'whatsapp-voice-workspace',
            'WhatsApp Text & Voice Agent',
            'whatsapp',
            'per_workspace',
            'text_voice',
            89.00,
            0,
            false,
            'Full WhatsApp text automation plus AI voice agent capabilities for a single workspace.',
            '["Single business workspace", "Everything in Text Agent", "AI Voice Note & Call Agent", "Priority hot-lead alerts"]'::jsonb,
            true,
            2
        ),
        (
            'whatsapp-text-all',
            'WhatsApp Text Agent (All Workspaces)',
            'whatsapp',
            'all_workspaces',
            'text_only',
            0.00,
            0,
            true,
            'Multi-workspace WhatsApp text automation for business owners managing multiple teams. Custom offer by NEXUS.',
            '["Unlimited business workspaces", "AI Text Outreach & Reply Agent", "Dedicated team onboarding", "Custom volume pricing via NEXUS call"]'::jsonb,
            true,
            3
        ),
        (
            'whatsapp-voice-all',
            'WhatsApp Text & Voice Agent (All Workspaces)',
            'whatsapp',
            'all_workspaces',
            'text_voice',
            0.00,
            0,
            true,
            'Multi-workspace WhatsApp text & voice AI suite across all your businesses. Custom offer by NEXUS.',
            '["Unlimited business workspaces", "Everything in Text & Voice Agent", "Cross-workspace reporting & SLA", "Custom enterprise pricing via NEXUS call"]'::jsonb,
            true,
            4
        )
        """
    )


def downgrade() -> None:
    op.drop_table("subscription_plans")
    op.drop_column("tenants", "plan_slug")
