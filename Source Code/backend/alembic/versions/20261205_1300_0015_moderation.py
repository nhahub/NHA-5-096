"""Platform moderation: abuse_flags, moderation_actions, user bans, tenant suspension, admin_message notifications.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-05 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind IN ('hot_lead', 'wants_management', 'wants_offer', 'needs_approval', 'channel_error', 'run_failed')"
NEW_KINDS = (
    "kind IN ('hot_lead', 'wants_management', 'wants_offer', 'needs_approval', 'channel_error', 'run_failed', "
    "'admin_message')"
)


def _base_columns() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("users", sa.Column("banned_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("banned_reason", sa.Text(), nullable=True))
    op.add_column("tenants", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("suspended_reason", sa.Text(), nullable=True))

    op.drop_constraint(op.f("ck_notifications_kind_valid"), "notifications", type_="check")
    op.create_check_constraint(op.f("ck_notifications_kind_valid"), "notifications", NEW_KINDS)

    op.create_table(
        "abuse_flags",
        *_base_columns(),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lead_name", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("categories", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("reviewed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("source IN ('lead_create', 'simulated_reply')", name=op.f("ck_abuse_flags_source_valid")),
        sa.CheckConstraint("severity IN ('low', 'medium', 'high')", name=op.f("ck_abuse_flags_severity_valid")),
        sa.CheckConstraint(
            "status IN ('open', 'dismissed', 'actioned')", name=op.f("ck_abuse_flags_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_abuse_flags_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_abuse_flags")),
    )
    op.create_index(op.f("ix_abuse_flags_tenant_id"), "abuse_flags", ["tenant_id"])
    op.create_index(op.f("ix_abuse_flags_user_id"), "abuse_flags", ["user_id"])
    op.create_index("ix_abuse_flags_status_created_at", "abuse_flags", ["status", "created_at"])

    op.create_table(
        "moderation_actions",
        *_base_columns(),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_role", sa.Text(), nullable=False),
        sa.Column("target_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("flag_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "action IN ('warn', 'ban', 'unban', 'suspend_tenant', 'unsuspend_tenant', 'dismiss')",
            name=op.f("ck_moderation_actions_action_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_moderation_actions_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_moderation_actions")),
    )
    op.create_index(op.f("ix_moderation_actions_tenant_id"), "moderation_actions", ["tenant_id"])
    op.create_index(op.f("ix_moderation_actions_target_user_id"), "moderation_actions", ["target_user_id"])


def downgrade() -> None:
    op.drop_table("moderation_actions")
    op.drop_table("abuse_flags")
    op.execute("DELETE FROM notifications WHERE kind = 'admin_message'")
    op.drop_constraint(op.f("ck_notifications_kind_valid"), "notifications", type_="check")
    op.create_check_constraint(op.f("ck_notifications_kind_valid"), "notifications", OLD_KINDS)
    op.drop_column("tenants", "suspended_reason")
    op.drop_column("tenants", "suspended_at")
    op.drop_column("users", "banned_reason")
    op.drop_column("users", "banned_at")
