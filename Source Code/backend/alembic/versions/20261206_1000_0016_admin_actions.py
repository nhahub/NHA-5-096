"""Audit log actions for admin accounts (/admin/admins): admin_created, admin_password_reset, admin_disabled,
admin_enabled.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-06 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "action IN ('warn', 'ban', 'unban', 'suspend_tenant', 'unsuspend_tenant', 'dismiss')"
NEW = (
    "action IN ('warn', 'ban', 'unban', 'suspend_tenant', 'unsuspend_tenant', 'dismiss', "
    "'admin_created', 'admin_password_reset', 'admin_disabled', 'admin_enabled')"
)
NAME = "ck_moderation_actions_action_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "moderation_actions", type_="check")
    op.create_check_constraint(op.f(NAME), "moderation_actions", NEW)


def downgrade() -> None:
    op.execute(
        "DELETE FROM moderation_actions WHERE action IN "
        "('admin_created', 'admin_password_reset', 'admin_disabled', 'admin_enabled')"
    )
    op.drop_constraint(op.f(NAME), "moderation_actions", type_="check")
    op.create_check_constraint(op.f(NAME), "moderation_actions", OLD)
