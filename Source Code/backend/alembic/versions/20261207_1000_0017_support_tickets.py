"""Customer support: support_tickets, support_messages, and the support_reply notification kind.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-07 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = (
    "kind IN ('hot_lead', 'wants_management', 'wants_offer', 'needs_approval', 'channel_error', 'run_failed', "
    "'admin_message')"
)
NEW_KINDS = (
    "kind IN ('hot_lead', 'wants_management', 'wants_offer', 'needs_approval', 'channel_error', 'run_failed', "
    "'admin_message', 'support_reply')"
)


def _base_columns() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.drop_constraint(op.f("ck_notifications_kind_valid"), "notifications", type_="check")
    op.create_check_constraint(op.f("ck_notifications_kind_valid"), "notifications", NEW_KINDS)

    op.create_table(
        "support_tickets",
        *_base_columns(),
        sa.Column("number", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), server_default="other", nullable=False),
        sa.Column("priority", sa.Text(), server_default="normal", nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("assigned_admin_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_message_by", sa.Text(), server_default="customer", nullable=False),
        sa.Column("customer_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('whatsapp', 'leads', 'agent', 'account', 'bug', 'other')",
            name=op.f("ck_support_tickets_category_valid"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')", name=op.f("ck_support_tickets_priority_valid")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'waiting_customer', 'resolved', 'closed')",
            name=op.f("ck_support_tickets_status_valid"),
        ),
        sa.CheckConstraint(
            "last_message_by IN ('customer', 'admin')", name=op.f("ck_support_tickets_last_message_by_valid")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_support_tickets_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_tickets")),
        sa.UniqueConstraint("number", name=op.f("uq_support_tickets_number")),
    )
    op.create_index(op.f("ix_support_tickets_tenant_id"), "support_tickets", ["tenant_id"])
    op.create_index(
        "ix_support_tickets_status_last_message_at", "support_tickets", ["status", "last_message_at"]
    )

    op.create_table(
        "support_messages",
        *_base_columns(),
        sa.Column("ticket_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_side", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "author_side IN ('customer', 'admin')", name=op.f("ck_support_messages_author_side_valid")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_support_messages_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ticket_id"],
            ["support_tickets.id"],
            name=op.f("fk_support_messages_ticket_id_support_tickets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_messages")),
    )
    op.create_index(op.f("ix_support_messages_tenant_id"), "support_messages", ["tenant_id"])
    op.create_index(op.f("ix_support_messages_ticket_id"), "support_messages", ["ticket_id"])


def downgrade() -> None:
    op.drop_table("support_messages")
    op.drop_table("support_tickets")
    op.execute("DELETE FROM notifications WHERE kind = 'support_reply'")
    op.drop_constraint(op.f("ck_notifications_kind_valid"), "notifications", type_="check")
    op.create_check_constraint(op.f("ck_notifications_kind_valid"), "notifications", OLD_KINDS)
